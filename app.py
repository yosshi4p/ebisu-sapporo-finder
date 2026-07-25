from __future__ import annotations

import copy
import json
import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from openai import APIError, OpenAI

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
app = Flask(__name__)

JST = ZoneInfo("Asia/Tokyo")
MODEL = os.getenv("OPENAI_MODEL", "gpt-5.6-luna")
SEARCH_PASSWORD = os.getenv("SEARCH_PASSWORD", "").strip()
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "1800"))
RATE_LIMIT_COUNT = int(os.getenv("RATE_LIMIT_COUNT", "6"))
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "600"))

# OpenAIのWeb検索を、信頼しやすい飲食店情報サイトと公式サイトに限定します。
SOURCE_DOMAINS = [
    "tabelog.com",
    "gnavi.co.jp",
    "hotpepper.jp",
    "sapporobeer.jp",
    "ginzalion.jp",
]

ALLOWED_BUSINESS_TYPES = {
    "指定なし",
    "居酒屋",
    "焼き鳥・焼きとん",
    "ビアホール・ビアバー",
    "和食",
    "焼肉",
    "イタリアン・洋食",
    "中華料理",
}

ALLOWED_BUDGETS = {
    "指定なし",
    "3,000円未満",
    "3,000〜4,000円",
    "4,000〜5,000円",
    "5,000〜7,000円",
    "7,000〜10,000円",
    "10,000円以上",
}

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_rate_history: dict[str, deque[float]] = defaultdict(deque)
_state_lock = threading.Lock()

RESTAURANT_SCHEMA = {
    "type": "object",
    "properties": {
        "restaurants": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "address": {"type": "string"},
                    "url": {"type": "string"},
                    "business_type": {"type": "string"},
                    "customer_price": {"type": "string"},
                    "course_name": {"type": "string"},
                    "sapporo_product": {"type": "string"},
                    "source_site": {"type": "string"},
                    "source_urls": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "verification_note": {"type": "string"},
                },
                "required": [
                    "name",
                    "address",
                    "url",
                    "business_type",
                    "customer_price",
                    "course_name",
                    "sapporo_product",
                    "source_site",
                    "source_urls",
                    "verification_note",
                ],
                "additionalProperties": False,
            },
        },
        "message": {"type": "string"},
    },
    "required": ["restaurants", "message"],
    "additionalProperties": False,
}


def _text(value: Any, *, max_length: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.strip().split())[:max_length]


def _allowed_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == domain or host.endswith(f".{domain}") for domain in SOURCE_DOMAINS)


def _unique_allowed_urls(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        url = _text(value, max_length=1000)
        if url and _allowed_url(url) and url not in result:
            result.append(url)
    return result[:5]


def _collect_urls(value: Any) -> list[str]:
    """OpenAIレスポンス内のWeb検索参照URLを再帰的に集めます。"""
    urls: list[str] = []

    def walk(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if key == "url" and isinstance(child, str) and _allowed_url(child):
                    if child not in urls:
                        urls.append(child)
                else:
                    walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    walk(value)
    return urls


def _normalize_result(
    raw: Any,
    *,
    max_results: int,
    consulted_urls: list[str],
    area: str,
    business_type_condition: str,
    customer_budget: str,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("AIの応答形式を読み取れませんでした。")

    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    items = raw.get("restaurants", [])
    if not isinstance(items, list):
        items = []

    for item in items:
        if not isinstance(item, dict):
            continue

        name = _text(item.get("name"), max_length=120)
        address = _text(item.get("address"), max_length=220)
        business_type = _text(item.get("business_type"), max_length=160)
        customer_price = _text(item.get("customer_price"), max_length=100)
        course_name = _text(item.get("course_name"), max_length=350)
        sapporo_product = _text(item.get("sapporo_product"), max_length=160)
        source_site = _text(item.get("source_site"), max_length=80)
        verification_note = _text(item.get("verification_note"), max_length=500)

        source_urls = _unique_allowed_urls(item.get("source_urls"))
        primary_url = _text(item.get("url"), max_length=1000)
        if primary_url and _allowed_url(primary_url) and primary_url not in source_urls:
            source_urls.insert(0, primary_url)
        if not source_urls:
            continue
        primary_url = source_urls[0]

        # 必須情報が欠けた候補や、重複した候補は表示しません。
        if not all([name, address, business_type, customer_price, course_name, sapporo_product]):
            continue
        key = (name.casefold(), address.casefold())
        if key in seen:
            continue
        seen.add(key)

        normalized.append(
            {
                "name": name,
                "address": address,
                "url": primary_url,
                "business_type": business_type,
                "customer_price": customer_price,
                "course_name": course_name,
                "sapporo_product": sapporo_product,
                "source_site": source_site or urlparse(primary_url).hostname or "参照サイト",
                "source_urls": source_urls,
                "verification_note": verification_note,
            }
        )
        if len(normalized) >= max_results:
            break

    return {
        "restaurants": normalized,
        "message": _text(raw.get("message"), max_length=500)
        or (
            "指定条件を確認できた店舗を表示しました。"
            if normalized
            else "すべての条件を同時に確認できる店舗が見つかりませんでした。"
        ),
        "search_criteria": {
            "area": area,
            "max_results": max_results,
            "business_type": business_type_condition,
            "customer_budget": customer_budget,
        },
        "consulted_sources": consulted_urls[:30],
        "generated_at": datetime.now(JST).isoformat(timespec="seconds"),
        "model": MODEL,
        "sample": False,
    }


def _build_prompt(
    area: str,
    beer_condition: str,
    max_results: int,
    business_type_condition: str,
    customer_budget: str,
) -> str:
    today = datetime.now(JST).date().isoformat()
    business_rule = (
        "業態は限定しない。"
        if business_type_condition == "指定なし"
        else f"希望業態は「{business_type_condition}」。表現が完全一致しなくても、意味上この業態に該当する店舗だけを対象にする。"
    )
    budget_rule = (
        "客単価は限定しないが、各店舗のディナー客単価または通常利用時の予算を必ず抽出する。"
        if customer_budget == "指定なし"
        else f"希望客単価は「{customer_budget}」。店舗ページに掲載されたディナー予算・平均予算がこの範囲に入る店舗だけを対象にする。"
    )

    return f"""
本日の日付は {today}（日本時間）です。公開中のWebページを検索し、次の条件をすべて満たす飲食店を希望件数{max_results}件まで抽出してください。

利用者の希望条件
- エリア: {area}
- {business_rule}
- {budget_rule}

必須条件
1. 所在地が「{area}」の飲食店である。
2. 「{beer_condition}」を現在取り扱っていることを、メニュー・ドリンク情報・公式情報などで確認できる。
3. 料理を含む「飲み放題付きコース」が現在掲載されている。単品飲み放題だけの店は除外する。

抽出項目
- 店名
- 住所
- URL
- 業態
- 客単価（ディナー予算、平均予算など。例「4,000〜4,999円」）
- 飲み放題付きコース名
- 確認できたサッポロビールの商品名

確認ルール
- 食べログ、ぐるなび、ホットペッパー、サッポロビール公式、店舗公式を優先する。
- 「ビールあり」だけではサッポロビール取扱いと判断しない。黒ラベル、ヱビス、SORACHI 1984など、サッポロビールの商品名が明記された根拠を探す。
- 住所・業態・客単価・ビール銘柄・飲み放題付きコース名を確認できない候補は出力しない。
- 客単価はコース価格そのものではなく、サイトに掲載されたディナー予算または平均利用予算を優先する。両方ある場合はディナー予算を使う。
- 検索結果の短い説明だけで断定せず、可能な限り店舗ページやコースページを開いて確認する。
- URLは根拠が最も明確なページを入れる。source_urlsには確認に使ったページを1〜3件入れる。
- 同じ店舗を重複させない。
- 推測、架空の店名・住所・コース名・客単価・URLは禁止。
- 条件を満たす店舗が希望件数より少ない場合は、件数を水増しせず、確認できた分だけ返す。
- business_typeは「居酒屋」「ビアホール」「焼き鳥」など簡潔にする。
- customer_priceは根拠ページの表記に近い形で返す。
- verification_noteには、業態、客単価、サッポロ商品名、飲み放題付きコースを確認した根拠を短く書く。
""".strip()


def _perform_search(
    area: str,
    beer_condition: str,
    max_results: int,
    business_type_condition: str,
    customer_budget: str,
) -> dict[str, Any]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEYが設定されていません。Renderまたは.envに登録してください。")

    client = OpenAI(api_key=api_key)
    response = client.responses.create(
        model=MODEL,
        reasoning={"effort": "low"},
        tools=[
            {
                "type": "web_search",
                "filters": {"allowed_domains": SOURCE_DOMAINS},
            }
        ],
        tool_choice="auto",
        include=["web_search_call.action.sources"],
        input=[
            {
                "role": "system",
                "content": (
                    "あなたは飲食店情報の調査・検証エージェントです。"
                    "利用者の希望件数・業態・客単価を守り、Web上の根拠が揃った店舗だけをJSONスキーマどおりに返してください。"
                ),
            },
            {
                "role": "user",
                "content": _build_prompt(
                    area,
                    beer_condition,
                    max_results,
                    business_type_condition,
                    customer_budget,
                ),
            },
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "restaurant_search_result",
                "strict": True,
                "schema": RESTAURANT_SCHEMA,
            }
        },
        max_output_tokens=7000,
        store=False,
    )

    output_text = response.output_text.strip()
    if not output_text:
        raise ValueError("AIから検索結果が返りませんでした。")

    raw = json.loads(output_text)
    response_dump = response.model_dump() if hasattr(response, "model_dump") else {}
    consulted_urls = _collect_urls(response_dump)
    return _normalize_result(
        raw,
        max_results=max_results,
        consulted_urls=consulted_urls,
        area=area,
        business_type_condition=business_type_condition,
        customer_budget=customer_budget,
    )


def _client_id() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.remote_addr or "unknown"


def _rate_limit_ok(client_id: str) -> bool:
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW_SECONDS
    with _state_lock:
        history = _rate_history[client_id]
        while history and history[0] < cutoff:
            history.popleft()
        if len(history) >= RATE_LIMIT_COUNT:
            return False
        history.append(now)
        return True


def _cache_key(
    area: str,
    beer_condition: str,
    max_results: int,
    business_type_condition: str,
    customer_budget: str,
) -> str:
    return json.dumps(
        [area, beer_condition, max_results, business_type_condition, customer_budget, MODEL],
        ensure_ascii=False,
    )


def _cache_get(key: str) -> dict[str, Any] | None:
    now = time.time()
    with _state_lock:
        item = _cache.get(key)
        if not item:
            return None
        saved_at, payload = item
        if now - saved_at > CACHE_TTL_SECONDS:
            _cache.pop(key, None)
            return None
        result = copy.deepcopy(payload)
        result["cached"] = True
        return result


def _cache_set(key: str, payload: dict[str, Any]) -> None:
    with _state_lock:
        _cache[key] = (time.time(), copy.deepcopy(payload))


@app.get("/")
def index() -> str:
    return render_template("index.html")


@app.get("/api/config")
def config() -> Any:
    return jsonify(
        {
            "password_required": bool(SEARCH_PASSWORD),
            "model": MODEL,
            "rate_limit_count": RATE_LIMIT_COUNT,
            "rate_limit_window_minutes": RATE_LIMIT_WINDOW_SECONDS // 60,
        }
    )


@app.get("/api/sample")
def sample() -> Any:
    sample_path = BASE_DIR / "static" / "sample-results.json"
    with sample_path.open("r", encoding="utf-8") as file:
        return jsonify(json.load(file))


@app.post("/api/search")
def search() -> Any:
    payload = request.get_json(silent=True) or {}

    if SEARCH_PASSWORD:
        supplied_password = _text(payload.get("password"), max_length=200)
        if supplied_password != SEARCH_PASSWORD:
            return jsonify({"error": "検索パスワードが違います。"}), 401

    if not _rate_limit_ok(_client_id()):
        return (
            jsonify(
                {
                    "error": f"検索回数が多いため、しばらくしてから再度お試しください。上限は{RATE_LIMIT_WINDOW_SECONDS // 60}分間に{RATE_LIMIT_COUNT}回です。"
                }
            ),
            429,
        )

    area = _text(payload.get("area"), max_length=100) or "東京都渋谷区恵比寿・恵比寿西・恵比寿南"
    beer_condition = _text(payload.get("beer_condition"), max_length=160) or "サッポロビールの商品（黒ラベル、ヱビス等）"

    try:
        max_results = int(payload.get("max_results", 8))
    except (TypeError, ValueError):
        max_results = 8
    max_results = min(max(max_results, 1), 15)

    business_type_condition = _text(payload.get("business_type"), max_length=80) or "指定なし"
    if business_type_condition not in ALLOWED_BUSINESS_TYPES:
        business_type_condition = "指定なし"

    customer_budget = _text(payload.get("customer_budget"), max_length=80) or "指定なし"
    if customer_budget not in ALLOWED_BUDGETS:
        customer_budget = "指定なし"

    key = _cache_key(
        area,
        beer_condition,
        max_results,
        business_type_condition,
        customer_budget,
    )
    cached = _cache_get(key)
    if cached:
        return jsonify(cached)

    try:
        result = _perform_search(
            area,
            beer_condition,
            max_results,
            business_type_condition,
            customer_budget,
        )
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 503
    except json.JSONDecodeError:
        return jsonify({"error": "検索結果のJSON解析に失敗しました。もう一度お試しください。"}), 502
    except APIError as exc:
        app.logger.exception("OpenAI API error")
        return jsonify({"error": f"OpenAI APIでエラーが発生しました: {exc.__class__.__name__}"}), 502
    except Exception:
        app.logger.exception("Search failed")
        return jsonify({"error": "検索中にエラーが発生しました。設定とRenderログを確認してください。"}), 500

    _cache_set(key, result)
    return jsonify(result)


@app.get("/health")
def health() -> Any:
    return jsonify({"status": "ok", "model": MODEL})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG") == "1")

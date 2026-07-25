# 恵比寿 サッポロ飲み放題 Finder

東京都渋谷区の恵比寿エリアで、利用者が選んだ条件に合う飲食店を検索・抽出するAIエージェントです。

## 利用者に尋ねる条件

1. 抽出する希望件数
2. 希望する業態
3. 希望する客単価

さらに、次の固定条件をすべて確認します。

- 恵比寿エリアにある
- サッポロビールの商品（黒ラベル、ヱビス等）を取り扱っている
- 料理を含む飲み放題付きコースがある

結果は、**店名・住所・URL・業態・客単価・コース名**の表で表示し、CSVでも保存できます。

## 客単価の扱い

- コース料金そのものではなく、食べログ等に掲載されたディナー予算・平均利用予算を優先します。
- 希望客単価を指定した場合は、その範囲に入ると確認できた店舗だけを抽出します。
- 客単価の根拠を確認できない店舗は表示しません。

## 仕組み

- Flaskの画面から検索条件を送信
- OpenAI Responses APIのWeb検索ツールを実行
- 食べログ、ぐるなび、ホットペッパー、サッポロビール公式、銀座ライオン公式を優先して確認
- 住所・業態・客単価・サッポロ商品名・飲み放題付き料理コース名の根拠が揃った候補だけをJSON化
- 表示結果をCSVダウンロード

サイトを直接スクレイピングするプログラムではありません。公開WebページをAIのWeb検索機能で確認します。

## ファイル構成

```text
ebisu-sapporo-finder/
├─ app.py
├─ requirements.txt
├─ render.yaml
├─ .python-version
├─ .env.example
├─ templates/
│  └─ index.html
├─ static/
│  ├─ app.js
│  ├─ style.css
│  └─ sample-results.json
└─ docs/
   ├─ ai-app-lab-card.html
   └─ ai-app-lab-with-new-card.html
```

## Windowsで動作確認

PowerShellで、このフォルダに移動して実行します。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

`.env`の次の行を、自分のAPIキーに書き換えます。

```env
OPENAI_API_KEY=sk-ここにAPIキー
```

起動します。

```powershell
python app.py
```

ブラウザで次を開きます。

```text
http://127.0.0.1:5000
```

APIキーを入れる前でも、画面の「サンプルを見る」で表示確認できます。

## GitHubへアップ

新しい空のGitHubリポジトリを作り、このフォルダの中身をリポジトリ直下に置きます。

```powershell
git init
git add .
git commit -m "Add Ebisu Sapporo restaurant finder"
git branch -M main
git remote add origin https://github.com/あなたのユーザー名/リポジトリ名.git
git push -u origin main
```

## Renderへ公開

`render.yaml`を入れているので、Blueprintとして作成できます。

1. Renderにログイン
2. **New → Blueprint**
3. このアプリのGitHubリポジトリを選択
4. `OPENAI_API_KEY`を入力
5. 公開利用の課金を抑えたい場合は、`SEARCH_PASSWORD`にも任意のパスワードを入力
6. Deployを実行

手動でWeb Serviceを作る場合の設定は次のとおりです。

| 項目 | 設定値 |
|---|---|
| Language | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `gunicorn app:app` |
| Health Check Path | `/health` |

公開後、次のようなURLが発行されます。

```text
https://ebisu-sapporo-finder.onrender.com
```

## AIアプリ研究所へ追加

1. `docs/ai-app-lab-card.html`を開く
2. `https://YOUR-SERVICE.onrender.com`をRenderの実際のURLに変更
3. `ai-app-lab.html`の `<div class="app-grid">` 内に貼り付ける
4. `git add`、`git commit`、`git push`で反映

現在のAI研究所ページにカードを追加した完成例は、`docs/ai-app-lab-with-new-card.html`です。

## API課金を守る設定

- 同じ検索条件を30分キャッシュ
- 希望件数・業態・客単価が異なる場合は別の検索として扱う
- 1利用者につき10分間に6回まで
- `SEARCH_PASSWORD`を設定すると、パスワードを知る人だけ検索可能
- OpenAI APIキーはブラウザに渡さず、Renderの環境変数だけで管理

## 注意

飲食店のビール銘柄、コース、客単価、価格、営業時間は変更されます。検索結果を予約や営業活動に使う前に、必ずリンク先と店舗への確認を行ってください。

const form = document.querySelector("#searchForm");
const searchButton = document.querySelector("#searchButton");
const sampleButton = document.querySelector("#sampleButton");
const csvButton = document.querySelector("#csvButton");
const resultPanel = document.querySelector("#resultPanel");
const resultBody = document.querySelector("#resultBody");
const resultMeta = document.querySelector("#resultMeta");
const statusMessage = document.querySelector("#statusMessage");
const tableWrap = document.querySelector("#tableWrap");
const sourceDetails = document.querySelector("#sourceDetails");
const sourceContent = document.querySelector("#sourceContent");
const passwordWrap = document.querySelector("#passwordWrap");
const modelBadge = document.querySelector("#modelBadge");

let currentRestaurants = [];

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function safeUrl(value) {
  try {
    const url = new URL(String(value));
    return ["http:", "https:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

function setLoading(message) {
  resultPanel.classList.remove("hidden");
  tableWrap.classList.add("hidden");
  csvButton.classList.add("hidden");
  sourceDetails.classList.add("hidden");
  statusMessage.className = "status-message loading";
  statusMessage.textContent = message;
  resultMeta.textContent = "";
}

function setError(message) {
  resultPanel.classList.remove("hidden");
  tableWrap.classList.add("hidden");
  csvButton.classList.add("hidden");
  sourceDetails.classList.add("hidden");
  statusMessage.className = "status-message error";
  statusMessage.textContent = message;
  resultMeta.textContent = "";
}

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("ja-JP", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function renderSources(data) {
  const restaurants = Array.isArray(data.restaurants) ? data.restaurants : [];
  const consulted = Array.isArray(data.consulted_sources) ? data.consulted_sources : [];

  const evidenceHtml = restaurants
    .filter((item) => item.verification_note)
    .map((item) => `<li><strong>${escapeHtml(item.name)}</strong><p class="verification">${escapeHtml(item.verification_note)}</p></li>`)
    .join("");

  const sourcesHtml = consulted
    .map((url) => safeUrl(url))
    .filter(Boolean)
    .map((url) => `<li><a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(url)}</a></li>`)
    .join("");

  if (!evidenceHtml && !sourcesHtml) {
    sourceDetails.classList.add("hidden");
    return;
  }

  sourceContent.innerHTML = `
    ${evidenceHtml ? `<h3>店舗ごとの確認内容</h3><ul>${evidenceHtml}</ul>` : ""}
    ${sourcesHtml ? `<h3>Web検索で参照したURL</h3><ul>${sourcesHtml}</ul>` : ""}
  `;
  sourceDetails.classList.remove("hidden");
}

function renderResults(data) {
  const restaurants = Array.isArray(data.restaurants) ? data.restaurants : [];
  const criteria = data.search_criteria && typeof data.search_criteria === "object" ? data.search_criteria : {};
  currentRestaurants = restaurants;
  resultPanel.classList.remove("hidden");

  statusMessage.className = "status-message";
  statusMessage.textContent = data.message || `${restaurants.length}件見つかりました。`;

  const meta = [];
  if (data.sample) meta.push("サンプルデータ");
  if (data.cached) meta.push("キャッシュ利用");
  if (criteria.max_results) meta.push(`希望件数: ${criteria.max_results}件`);
  if (criteria.business_type) meta.push(`業態: ${criteria.business_type}`);
  if (criteria.customer_budget) meta.push(`客単価: ${criteria.customer_budget}`);
  if (data.generated_at) meta.push(`検索日時: ${formatDate(data.generated_at)}`);
  if (data.model && !data.sample) meta.push(`モデル: ${data.model}`);
  resultMeta.textContent = meta.join(" ／ ");

  resultBody.innerHTML = restaurants.map((item) => {
    const url = safeUrl(item.url);
    return `
      <tr>
        <td>
          <span class="store-name">${escapeHtml(item.name)}</span>
          <span class="product-note">${escapeHtml(item.sapporo_product)}</span>
        </td>
        <td>${escapeHtml(item.address)}</td>
        <td>${escapeHtml(item.business_type)}</td>
        <td><span class="price-note">${escapeHtml(item.customer_price)}</span></td>
        <td>${escapeHtml(item.course_name)}</td>
        <td>${url ? `<a class="source-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">ページを開く ↗</a>` : "―"}</td>
      </tr>
    `;
  }).join("");

  tableWrap.classList.toggle("hidden", restaurants.length === 0);
  csvButton.classList.toggle("hidden", restaurants.length === 0);
  renderSources(data);
  resultPanel.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadConfig() {
  try {
    const response = await fetch("/api/config");
    if (!response.ok) return;
    const config = await response.json();
    passwordWrap.classList.toggle("hidden", !config.password_required);
    modelBadge.textContent = config.model ? `AI検索・${config.model}` : "AI検索";
  } catch {
    // 設定表示に失敗しても検索画面は使用できます。
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  searchButton.disabled = true;
  sampleButton.disabled = true;
  setLoading("希望件数・業態・客単価と、サッポロビール・飲み放題条件を照合しています…");

  const payload = {
    area: document.querySelector("#area").value,
    beer_condition: document.querySelector("#beerCondition").value,
    max_results: Number(document.querySelector("#maxResults").value),
    business_type: document.querySelector("#businessType").value,
    customer_budget: document.querySelector("#customerBudget").value,
    password: document.querySelector("#password").value,
  };

  try {
    const response = await fetch("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "検索に失敗しました。");
    renderResults(data);
  } catch (error) {
    setError(error.message || "検索に失敗しました。");
  } finally {
    searchButton.disabled = false;
    sampleButton.disabled = false;
  }
});

sampleButton.addEventListener("click", async () => {
  searchButton.disabled = true;
  sampleButton.disabled = true;
  setLoading("サンプルデータを読み込んでいます…");
  try {
    const response = await fetch("/api/sample");
    const data = await response.json();
    if (!response.ok) throw new Error("サンプルを読み込めませんでした。");
    renderResults(data);
  } catch (error) {
    setError(error.message || "サンプルを読み込めませんでした。");
  } finally {
    searchButton.disabled = false;
    sampleButton.disabled = false;
  }
});

csvButton.addEventListener("click", () => {
  if (!currentRestaurants.length) return;

  const rows = [
    ["店名", "住所", "URL", "業態", "客単価", "コース名", "サッポロ商品"],
    ...currentRestaurants.map((item) => [
      item.name,
      item.address,
      item.url,
      item.business_type,
      item.customer_price,
      item.course_name,
      item.sapporo_product,
    ]),
  ];

  const csv = rows
    .map((row) => row.map((cell) => `"${String(cell ?? "").replaceAll('"', '""')}"`).join(","))
    .join("\r\n");
  const blob = new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `ebisu-sapporo-restaurants-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
});

loadConfig();

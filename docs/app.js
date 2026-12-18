"use strict";

/* ===== 契約常數 ===== */
const SUPPORTED_SCHEMA = 1;   // 必須與 docs/forms.json 的 schema_version 一致
const RECENT_DAYS = 30;       // 「新版」徽章的有效天數

/* 7 個統一分類，順序固定（與 scraper/sources.json 的枚舉一致） */
const CAT_ORDER = ["賠償", "保單管理", "保費繳付", "稅務申報", "投資相連", "一般保險", "團體保險"];

/* ===== 狀態（只有這五個可變） ===== */
let DATA = { schema_version: null, sources: [], forms: [] };
let company = "全部";
let category = "全部";
let recentOnly = false;
let query = "";

/* ===== 小工具 ===== */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const fmtSize = n => !n ? "" : n >= 1048576
  ? (n / 1048576).toFixed(1) + " MB"
  : Math.max(1, Math.round(n / 1024)) + " KB";

/* 各家官網用字不同（賬／帳、滙／匯…），搜尋時視為同一個字 */
const VAR = { "賬": "帳", "滙": "匯", "証": "證", "裏": "裡", "户": "戶", "綫": "線", "衞": "衛",
  "啓": "啟", "羣": "群", "麪": "麵", "峯": "峰", "着": "著", "爲": "為", "僞": "偽", "污": "汙",
  "竪": "豎", "缐": "線", "鈎": "鉤", "台": "臺" };
const norm = s => String(s).toLowerCase()
  .replace(/[賬滙証裏户綫衞啓羣麪峯着爲僞污竪缐鈎台]/g, c => VAR[c]);

/* 中文關鍵字 → 官網常見英文寫法（官網標題多為英文） */
const SYN = {
  "轉數快": ["fps", "faster payment"], "退保": ["surrender", "cancel"], "受益人": ["beneficiar"],
  "理賠": ["claim"], "索償": ["claim"], "賠償": ["claim"], "貸款": ["loan"], "保單貸款": ["policy loan"],
  "地址": ["address", "contact", "personal particular", "personal detail"], "聯絡": ["contact"],
  "自動轉賬": ["autopay", "direct debit", "ebankin", "e-bankin"], "直接付款": ["direct debit"],
  "提取": ["withdrawal"], "轉讓": ["ownership", "assignment", "transfer"], "持有人": ["owner", "policyholder"],
  "稅務": ["tax", "self-cert", "crs", "fatca"], "身故": ["death"], "危疾": ["critical illness", "major illness"],
  "住院": ["hospital"], "意外": ["accident"], "門診": ["outpatient"], "醫療": ["medical"],
  "復效": ["reinstat"], "付款": ["payment"], "繳費": ["premium", "payment"], "保費": ["premium"],
  "更改": ["change", "amend", "alteration"], "補發": ["duplicate", "reprint", "replacement"],
  "簽名": ["signature"], "投資": ["investment", "fund", "switch"], "授權": ["authori"], "年金": ["annuity"]
};
const termsFor = w => [w, ...Object.entries(SYN)
  .filter(([k]) => norm(k).includes(w) || w.includes(norm(k)))
  .flatMap(([, v]) => v)];

/* ===== 判斷「新版」 ===== */
const isRecent = f => {
  if (!f.last_changed || f.last_changed === DATA.baseline_date) return false;
  // 新加入的公司：上線當天收錄的表格不算「新版」
  if (f.last_changed === (DATA.company_baseline || {})[f.company]) return false;
  const t = Date.parse(f.last_changed + "T00:00:00+08:00");
  return Number.isFinite(t) && (Date.now() - t) / 864e5 <= RECENT_DAYS;
};

/* 搜尋時比對的欄位 */
const hay = f => [f.title, f.category, f.filename, f.company_name].join(" ");

/* 來源狀態分三種，不要混為一談：
   ok=true      正常更新
   ok=false + error 以「本次未執行」開頭 → 這家根本還沒接入爬蟲，只是留著示範資料
   ok=false 其他 → 真的抓取失敗（官網改版、連不上…）才值得跳警告 */
const NOT_RUN = "本次未執行";
const isNotRun = s => !s.ok && String(s.error || "").startsWith(NOT_RUN);
const pendingCompanies = () =>
  new Set((DATA.sources || []).filter(isNotRun).map(s => s.company));

/* ===== 篩選與排序 ===== */
const companyNames = () => {
  const fromSources = (DATA.sources || []).map(s => s.name);
  const extra = DATA.forms.map(f => f.company_name).filter(n => !fromSources.includes(n));
  return [...fromSources, ...new Set(extra)];
};

/* 目前公司範圍內出現過的分類，按固定順序排 */
function categoryNames() {
  const seen = new Set(DATA.forms
    .filter(f => company === "全部" || f.company_name === company)
    .map(f => f.category));
  const rank = c => { const i = CAT_ORDER.indexOf(c); return i < 0 ? 99 : i; };
  return [...seen].sort((a, b) => (rank(a) - rank(b)) || a.localeCompare(b, "zh-Hant"));
}

/* 每家的份數（不受「近期更新」影響，否則切換後全部變 0 很像壞掉） */
function countsByCompany() {
  const m = {};
  for (const f of DATA.forms) m[f.company_name] = (m[f.company_name] || 0) + 1;
  return m;
}

const isFiltered = () => company !== "全部" || category !== "全部" || recentOnly || query.trim() !== "";

function visibleRows() {
  const words = norm(query.trim()).split(/\s+/).filter(Boolean);
  const rows = DATA.forms.filter(f =>
    (company === "全部" || f.company_name === company) &&
    (category === "全部" || f.category === category) &&
    (!recentOnly || isRecent(f)) &&
    words.every(w => termsFor(w).some(t => norm(hay(f)).includes(norm(t)))));

  if (recentOnly) {
    return rows.sort((a, b) => String(b.last_changed).localeCompare(String(a.last_changed)));
  }
  const order = companyNames();
  return rows.sort((a, b) =>
    (order.indexOf(a.company_name) - order.indexOf(b.company_name)) ||
    a.category.localeCompare(b.category, "zh-Hant") ||
    a.title.localeCompare(b.title, "zh-Hant"));
}

/* ===== 圖示 ===== */
const WARN_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 2.8 19.5h18.4z"/>' +
  '<path d="M12 10v4.5M12 17.2h.01"/></svg>';
const GO_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6"/>' +
  '<path d="m20 4-9 9"/><path d="M19 14v5.5H4.5V5H10"/></svg>';
const EMPTY_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/>' +
  '<path d="m19.5 19.5-4-4"/><path d="M8 10.5h5"/></svg>';

/* ===== 渲染 ===== */
function card(f) {
  const badge = isRecent(f) ? '<span class="badge">新版</span>' : "";
  const demo = pendingCompanies().has(f.company) ? '<span class="tag">示範資料</span>' : "";
  const bits = ["更新於 " + f.last_changed, fmtSize(f.size)].filter(Boolean);
  const sub = (demo ? demo : "") + bits.map(esc).join('<span class="dot">・</span>');
  const unknown = f.sha256 == null
    ? '<p class="note"><span class="chk">版本未確認</span>上次未能下載，可能已有更新</p>' : "";
  return `<article class="card">
      <div>
        <h3 class="title">${badge}${esc(f.title)}</h3>
        <p class="sub">${sub}</p>
        ${unknown}
      </div>
      <a class="btn" href="${esc(f.url)}" target="_blank" rel="noopener">開啟 PDF${GO_ICON}</a>
    </article>`;
}

function groupHead(f, n) {
  return `<h2 class="group"><b>${esc(f.company_name)}</b>` +
    `<span class="sep">/</span><span class="cat">${esc(f.category)}</span>` +
    `<span class="cnt">${n}</span></h2>`;
}

function render() {
  const rows = visibleRows();

  /* 先數每個分組有幾筆，標題右邊才好顯示份數 */
  const counts = new Map();
  if (!recentOnly) {
    for (const f of rows) {
      const k = f.company_name + "｜" + f.category;
      counts.set(k, (counts.get(k) || 0) + 1);
    }
  }

  let html = "", last = "";
  for (const f of rows) {
    const g = recentOnly ? "" : f.company_name + "｜" + f.category;
    if (g && g !== last) { html += groupHead(f, counts.get(g)); last = g; }
    html += card(f);
  }

  $("list").innerHTML = html || `<div class="empty">${EMPTY_ICON}` +
    `<strong>找不到符合的表格</strong>換個關鍵字，或清除篩選看全部` +
    (isFiltered() ? '<br><button class="reset" data-reset>清除全部篩選</button>' : "") + `</div>`;

  renderMeta(rows.length);
  syncChips();
}

function renderMeta(n) {
  const parts = [`共 <b>${n}</b> 份`];
  if (company !== "全部") parts.push(esc(company));
  if (category !== "全部") parts.push(esc(category));
  if (recentOnly) parts.push("近 " + RECENT_DAYS + " 天有更新");

  $("meta").innerHTML = parts.join('<span class="dot">・</span>') +
    (isFiltered() ? '<button class="reset" data-reset>清除篩選</button>' : "");
}

function buildChips() {
  const nRecent = DATA.forms.filter(isRecent).length;
  const counts = countsByCompany();
  $("bar").innerHTML =
    `<button class="chip recent${recentOnly ? " on" : ""}" data-recent aria-pressed="${recentOnly}">` +
      `近期更新${nRecent ? `<span class="n">${nRecent}</span>` : ""}</button>` +
    ["全部", ...companyNames()].map(n => {
      const num = n === "全部" ? DATA.forms.length : (counts[n] || 0);
      return `<button class="chip${n === company ? " on" : ""}" data-co="${esc(n)}" ` +
        `aria-pressed="${n === company}">${esc(n)}<span class="n">${num}</span></button>`;
    }).join("");
}

function buildCatChips() {
  const cats = categoryNames();
  const row = $("catrow");
  // 只有一個分類時，這排沒有資訊量，乾脆不收
  if (cats.length < 2) { row.hidden = true; $("catbar").innerHTML = ""; return; }
  row.hidden = false;
  $("catbar").innerHTML = ["全部", ...cats].map(c =>
    `<button class="chip${c === category ? " on" : ""}" data-cat="${esc(c)}" ` +
    `aria-pressed="${c === category}">${esc(c)}</button>`).join("");
}

function syncChips() {
  $("bar").querySelectorAll("[data-co]").forEach(b => {
    const on = b.dataset.co === company;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  const r = $("bar").querySelector("[data-recent]");
  if (r) {
    r.classList.toggle("on", recentOnly);
    r.setAttribute("aria-pressed", String(recentOnly));
  }
  $("catbar").querySelectorAll("[data-cat]").forEach(b => {
    const on = b.dataset.cat === category;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  $("clear").hidden = query === "";
}

function renderWarn() {
  // 只警告「真的抓取失敗」；還沒接入的公司不算失敗，見下面 renderFooter
  const bad = (DATA.sources || []).filter(s => !s.ok && !isNotRun(s));
  $("warn").innerHTML = bad.length
    ? `<div class="warn" role="status">${WARN_ICON}<span>${bad.map(s => esc(s.name)).join("、")}` +
      ` 最近一次更新失敗，顯示的可能不是最新版本，請以官網為準。</span></div>`
    : "";
}

function renderFooter() {
  const pending = [...pendingCompanies()]
    .map(c => ((DATA.sources || []).find(s => s.company === c) || {}).name || c);

  $("ft").innerHTML =
    `<div class="row"><span><b>${(DATA.sources || []).length}</b> 家公司</span>` +
      `<span class="dot">・</span><span><b>${DATA.forms.length}</b> 份表格</span>` +
      `<span class="dot">・</span><span>資料時間 ${esc(DATA.generated_at || "—")}</span></div>` +
    `<div class="row">每天自動檢查一次官網，表格以官網最新版本為準。</div>` +
    (pending.length
      ? `<div class="row">尚未接入自動更新：${pending.map(esc).join("、")}（目前只顯示少量示範資料）</div>`
      : "");
}

/* ===== 重設 ===== */
function resetAll() {
  company = "全部";
  category = "全部";
  recentOnly = false;
  query = "";
  $("q").value = "";
  buildChips();
  buildCatChips();
  render();
}

/* ===== 事件 ===== */
$("bar").addEventListener("click", e => {
  const co = e.target.closest("[data-co]");
  if (co) {
    company = co.dataset.co;
    // 換公司後，原本選的分類可能不存在了
    if (category !== "全部" && !categoryNames().includes(category)) category = "全部";
    buildChips();
    buildCatChips();
    render();
    return;
  }
  if (e.target.closest("[data-recent]")) { recentOnly = !recentOnly; render(); }
});

$("catbar").addEventListener("click", e => {
  const c = e.target.closest("[data-cat]");
  if (!c) return;
  category = c.dataset.cat;
  render();
});

document.addEventListener("click", e => {
  if (e.target.closest("[data-reset]")) resetAll();
});

$("q").addEventListener("input", e => {
  query = e.target.value;
  $("clear").hidden = query === "";
  render();
});

$("clear").addEventListener("click", () => {
  query = "";
  $("q").value = "";
  $("clear").hidden = true;
  $("q").focus();
  render();
});

/* 按 / 直接跳到搜尋框 */
document.addEventListener("keydown", e => {
  if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) {
    e.preventDefault();
    $("q").focus();
  }
  if (e.key === "Escape" && document.activeElement === $("q")) {
    $("clear").click();
  }
});

/* 捲動後才給黏頂列加陰影，靜止時保持乾淨 */
const sticky = document.querySelector(".sticky");
const onScroll = () => sticky.classList.toggle("stuck", window.scrollY > 6);
window.addEventListener("scroll", onScroll, { passive: true });

/* ===== 啟動 ===== */
(async function boot() {
  onScroll();
  try {
    const r = await fetch("forms.json", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();

    if (d.schema_version !== SUPPORTED_SCHEMA) {
      $("tagline").textContent = "資料格式已更新，請重新整理頁面";
      $("list").innerHTML = `<div class="empty"><strong>資料格式已更新</strong>` +
        `本頁需要的資料版本是 ${SUPPORTED_SCHEMA}，線上資料是 ${esc(d.schema_version)}</div>`;
      return;
    }

    DATA = d;
    $("tagline").textContent = `${(d.sources || []).length} 家公司・${d.forms.length} 份表格` +
      `・${d.generated_at || ""}`;
    renderWarn();
    buildChips();
    buildCatChips();
    render();
    renderFooter();
  } catch (e) {
    $("tagline").textContent = "載入失敗，請檢查網路後重新整理";
    $("list").innerHTML = `<div class="empty"><strong>讀取不到表格資料</strong>` +
      `請確認 forms.json 存在，且是用 http:// 開啟本頁（file:// 會被瀏覽器擋下）<br>` +
      `<span>${esc(e.message)}</span></div>`;
  }
})();

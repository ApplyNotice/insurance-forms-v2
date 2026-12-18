#!/usr/bin/env python3
"""抓取保險公司官網的表格清單，輸出 docs/forms.json（S2）。

設計原則（與原專案 scraper 的差別）：
- 沒有 Playwright、沒有 Telegram、沒有加密檔案庫，只用 requests + BeautifulSoup
- 分三層：解析（純函數，輸入 HTML 字串）／下載（算 sha256）／合併（跟舊資料對比）
- 單份下載失敗就算這家公司這次「不成功」（ok=false），不再用「失敗超過一半才報錯」
- 故意不做併發：178 份依次下載約 2–4 分鐘，對官網比較客氣

用法（在專案根目錄）：
    python scraper/scrape.py                      # 抓 sources.json 裡所有公司
    python scraper/scrape.py --company AIA        # 只抓一家（其餘沿用舊資料）
    python scraper/scrape.py --no-download        # 只更新清單，不算 sha256（快）
    python scraper/scrape.py --limit 5 --dry-run  # 只抓 5 筆、只印結果不寫檔
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse, unquote

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(ROOT, "docs", "forms.json")
SOURCES_FILE = os.path.join(ROOT, "scraper", "sources.json")

TZ = datetime.timezone(datetime.timedelta(hours=8))
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
}
SCHEMA_VERSION = 1

# 契約規定的 7 個分類，順序固定
CATEGORIES = ["賠償", "保單管理", "保費繳付", "稅務申報", "投資相連", "一般保險", "團體保險"]
FALLBACK_CATEGORY = "一般保險"   # 無法判斷時的落點，保證 category 一定在枚舉內

# 這些字樣不算表格名稱（「下載」「PDF」等）
GENERIC_RE = re.compile(
    r"^(?:下載表格|下載|按此下載|按此|表格|檔案|download form|download|click here|pdf|"
    r"opens in a new tab|在新視窗開啟|於新視窗開啟|中文|英文|繁|简|eng|english|chi|"
    r"[\s()（）\[\]【】｜|/:：.\-–—]|\d+(?:\.\d+)?\s*[km]b)+$", re.I)
NOISE_RE = re.compile(
    r"\s*(opens in a new tab|在新視窗開啟|（?\(?\s*pdf\s*\)?）?|\(\s*\d+(\.\d+)?\s*[KM]B\s*\))\s*$", re.I)
LANG_NOTE = re.compile(r"\s*[–\-—]\s*(繁體中文\s*[/／]\s*英文|英文\s*[/／]\s*繁體中文|中英對照)\s*$")
CJK_RE = re.compile(r"[一-鿿]")
HIDDEN_RE = re.compile(r"visuallyhidden|visually-hidden|sr-only|screen-reader")

# 各家官網把「一列」包起來的 class 名稱各不相同（row / item / list-item…）
ROW_RE = re.compile(r"(?:\b|[-_])(row|item|list-item|list__item)(?:\b|[-_])", re.I)

# 標題要含這些字才算「表格」（用來濾掉說明書、小冊子、產品單張）
FORM_WORD_RE = re.compile(
    r"表|書|申請|授權|聲明|申報|報告|通知|證明|補充|form|application|declaration|authori|request|notice|claim",
    re.I)


# ---------------------------------------------------------------- 小工具

def now() -> datetime.datetime:
    return datetime.datetime.now(TZ)


def today_str() -> str:
    return now().strftime("%Y-%m-%d")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def is_generic(text: str) -> bool:
    t = clean(text)
    return not t or bool(GENERIC_RE.match(t))


def tidy_title(t: str) -> str:
    t = clean(re.sub(r"\s*\(?PDF\)?\s*[\d.]+\s*[KM]B\)?", " ", t or "", flags=re.I))
    for _ in range(2):
        t = NOISE_RE.sub("", t)
    t = re.sub(r"^\d{1,2}\.\s*", "", t)          # 去掉開頭編號「3. 」
    return clean(t)                              # 「– 簡體中文」要留著，否則繁簡版本同名分不出


def filename_of(url: str) -> str:
    return unquote(os.path.basename(urlparse(url).path))


def form_id(url: str) -> str:
    """連接鍵：同一份表格永遠同一個 id，改版也不會變。"""
    return hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- 解析（純函數）

def prev_text(a: Tag) -> str:
    """連結本身沒有可用文字時，去同一列的其他位置找標題。

    保誠（PRU）：<tr><td>表格名稱</td><td><a>下載表格</a></td></tr>
    這種情況標題在左邊那一格，不會跑。
    """
    tr = a.find_parent("tr")
    if tr is not None:
        for cell in tr.find_all("td"):
            if cell.find("a", href=lambda h: h and ".pdf" in h.lower()) is not None:
                continue
            t = clean(cell.get_text(" "))
            if 4 <= len(t) <= 200 and not is_generic(t):
                return t

    # 沒有 table 的網站：只在「同一列」的容器裡找，不要跨到上一列去
    row = a.find_parent(class_=ROW_RE)
    if row is None:
        return ""
    for el in row.find_all(["a", "span", "p", "div"]):
        if el is a or el.find_parent("a") is a:
            continue
        if el.find("a") is not None:
            continue
        t = clean(el.get_text(" "))
        if 4 <= len(t) <= 200 and not is_generic(t):
            return t
    return ""


def title_of(a: Tag, url: str, source: dict) -> str:
    """取表格名稱：連結文字 → 同列其他儲存格 → title/aria-label → 檔名。"""
    text = clean(a.get_text(" "))
    usable = (len(text) >= 4 or (CJK_RE.search(text) and len(text) >= 2)) and not is_generic(text)

    if not usable and source.get("title_from_previous"):
        prev = prev_text(a)
        if prev:
            text, usable = prev, True

    if usable:
        return tidy_title(text)

    for attr in ("title", "aria-label", "data-title"):
        v = clean(a.get(attr) or "")
        if (len(v) >= 4 and not is_generic(v) and not v.lower().endswith(".pdf")
                and not re.fullmatch(r"[A-Z0-9_\-]+", v)):     # 排除 PWS_HK_EN_G566 這類代碼
            return tidy_title(v)
    name = re.sub(r"(\.pdf)+(\.coredownload\.inline\.pdf)?$", "", filename_of(url), flags=re.I)
    return tidy_title(re.sub(r"[-_]+", " ", name))


def category_of(a: Tag, url: str, source: dict) -> str:
    """分類優先序：網址路徑 → 指定 class 的標題 → 最近的標題 → 失敗就用「一般保險」。"""
    low = url.lower()
    for key, name in source.get("path_categories", {}).items():
        if key.lower() in low:
            return name if name in CATEGORIES else FALLBACK_CATEGORY

    cmap = source.get("category_map", {})
    names = []

    # 有些官網的分類不是 <h2>，而是帶特定 class 的元素（例如保誠的 tab 標題）
    cls = source.get("category_heading_class")
    if cls:
        el = a.find_previous(class_=cls)
        if el is not None and clean(el.get_text(" ")):
            names.append(clean(el.get_text(" ")))

    heading = a.find_previous(["h2", "h3", "h4", "h5"])
    if heading is not None:
        names.append(clean(heading.get_text(" ")))

    for name in names:
        if not (2 <= len(name) <= 80):
            continue
        if name in cmap:
            return cmap[name] if cmap[name] in CATEGORIES else FALLBACK_CATEGORY
        if name in CATEGORIES:
            return name
    return FALLBACK_CATEGORY


def apply_title_rules(title: str, category: str, source: dict) -> str:
    """依標題關鍵字改分類。from 有寫就只在原本屬於那些分類時才改。"""
    for rule in source.get("title_rules") or []:
        limit = rule.get("from")
        if limit and category not in limit:
            continue
        if re.search(rule.get("match", ""), title, re.I):
            to = rule.get("to")
            if to in CATEGORIES:
                return to
    return category


def payload_html(html_text: str, script_id: str) -> str:
    """有些網站（Next.js）把表格清單放在 <script id="__NEXT_DATA__"> 的 JSON 裡，
    DOM 上根本沒有這些連結。把 JSON 裡所有含 <a> 與 .pdf 的字串接起來，
    當成一頁 HTML 交給後面的解析流程。"""
    m = re.search(
        r'<script[^>]*id="%s"[^>]*>(.*?)</script>' % re.escape(script_id),
        html_text, re.S)
    if not m:
        return html_text
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return html_text

    frags: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str) and "<a" in node and ".pdf" in node.lower():
            frags.append(node)

    walk(data)
    return "".join(frags) if frags else html_text


def extract(html_text: str, page_url: str, source: dict) -> list[dict]:
    """把一頁 HTML 變成 [{url, title, category}]，同一個網址只留一筆。

    分兩趟掃：
    第一趟收集「同一個 PDF」的所有連結文字。很多官網一份表格有兩個連結
    （一個是圖示按鈕寫「下載」，一個是文字連結寫真正名稱），
    所以要先知道整頁哪個連結講得出名字，再回頭補給按鈕那一個。
    """
    if source.get("json_payload"):
        html_text = payload_html(html_text, source["json_payload"])
    soup = BeautifulSoup(html_text, "html.parser")
    for el in soup.find_all(class_=HIDDEN_RE):      # 螢幕閱讀器專用的隱藏字
        el.decompose()

    anchors: list[tuple[Tag, str]] = []
    texts: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("javascript:", "mailto:", "tel:")):
            continue
        url = urljoin(page_url, href).split("#")[0]
        if ".pdf" not in url.lower():
            continue
        anchors.append((a, url))
        t = clean(a.get_text(" "))
        if t and not is_generic(t) and len(t) >= 4 and url not in texts:
            texts[url] = t

    include = [x.lower() for x in source.get("include", [])]
    exclude = [x.lower() for x in source.get("exclude", [])]
    keep_cats = source.get("include_categories")
    require_form = bool(source.get("require_form_word"))
    from_prev = bool(source.get("title_from_previous"))
    found: dict[str, dict] = {}

    for a, url in anchors:
        if url in found:
            continue
        title = tidy_title(texts[url]) if url in texts else ""
        if not title and from_prev:
            title = tidy_title(prev_text(a))
        if not title:
            title = title_of(a, url, source)

        hay = (url + " " + title).lower()
        if any(x in hay for x in exclude):
            continue
        if include and not any(x in hay for x in include):
            continue
        if require_form and not FORM_WORD_RE.search(title):
            continue
        category = apply_title_rules(title, category_of(a, url, source), source)
        if keep_cats and category not in keep_cats:
            continue
        found[url] = {"url": url, "title": title, "category": category}

    return list(found.values())


# ---------------------------------------------------------------- 網路

def fetch_page(session: requests.Session, url: str, retries: int = 2) -> str:
    """抓一個頁面。失敗會退避重試，仍失敗就把最後一個例外拋給呼叫端印原因。"""
    last = None
    for attempt in range(retries + 1):
        try:
            r = session.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            r.encoding = r.apparent_encoding or "utf-8"
            return r.text
        except Exception as e:                       # noqa: BLE001
            last = e
            if attempt < retries:
                wait = 3 * (attempt + 1)
                print(f"     （第 {attempt + 1} 次失敗：{type(e).__name__}，{wait} 秒後重試）")
                time.sleep(wait)
    raise last


def digest_of(session: requests.Session, url: str, retries: int = 1) -> tuple[str, int]:
    """下載整個 PDF 算 sha256；不是 PDF 就當失敗（防止抓到錯誤頁）。"""
    last = None
    for attempt in range(retries + 1):
        try:
            r = session.get(requests.utils.requote_uri(url), headers=HEADERS, timeout=90, stream=True)
            r.raise_for_status()
            h, size, head = hashlib.sha256(), 0, b""
            for chunk in r.iter_content(65536):
                if not head:
                    head = chunk[:1024]
                h.update(chunk)
                size += len(chunk)
            if size < 500 or b"%PDF" not in head:
                raise ValueError("下載內容不是 PDF（官網可能擋下或改版）")
            return h.hexdigest(), size
        except Exception as e:                       # noqa: BLE001 — 任何下載問題都只影響這一份
            last = e
            if attempt < retries:
                time.sleep(2)
    raise RuntimeError(str(last)[:180])


# ---------------------------------------------------------------- 讀寫

def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def bad_category_values(sources: list[dict]) -> list[str]:
    """sources.json 裡的分類值必須是 7 個枚舉之一，否則會被靜默降級成「一般保險」。"""
    bad = []
    for s in sources:
        for field in ("path_categories", "category_map"):
            for key, value in (s.get(field) or {}).items():
                if value not in CATEGORIES:
                    bad.append(f"{s.get('company')}.{field}[{key!r}] = {value!r}")
        for rule in s.get("title_rules") or []:
            if rule.get("to") not in CATEGORIES:
                bad.append(f"{s.get('company')}.title_rules[→{rule.get('to')!r}]")
        for page in s.get("pages") or []:
            if isinstance(page, dict) and page.get("category") not in (None, *CATEGORIES):
                bad.append(f"{s.get('company')}.pages[{page.get('category')!r}]")
    return bad


def write_json(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)                            # 原子替換，寫一半不會毀掉舊檔


# ---------------------------------------------------------------- 核心

def scrape_company(session, source, prev_forms, today, args):
    """回傳 (entries, status)。抓不到就沿用舊資料並標 ok=false。"""
    company, name = source["company"], source["name"]
    old = [f for f in prev_forms.values() if f["company"] == company]
    errors, items = [], []
    explicit: set[str] = set()      # 由分頁設定直接指定分類的網址，落「一般保險」不算意外

    for page in source["pages"]:
        page_url = page["url"] if isinstance(page, dict) else page
        page_cat = page.get("category") if isinstance(page, dict) else None
        try:
            html_text = fetch_page(session, page_url)
        except Exception as e:                       # noqa: BLE001
            reason = f"{type(e).__name__}: {str(e)[:120]}"
            print(f"  ✗ 頁面抓取失敗：{page_url}")
            print(f"     {reason}")
            errors.append(f"頁面抓取失敗（{page_url}）：{reason}")
            continue
        page_items = extract(html_text, page_url, source)
        if page_cat:
            for it in page_items:
                it["category"] = page_cat if page_cat in CATEGORIES else FALLBACK_CATEGORY
                # 整頁指定分類會蓋掉 extract 判斷的結果，所以標題規則要在這之後再套一次
                it["category"] = apply_title_rules(it["title"], it["category"], source)
                explicit.add(it["url"])
        print(f"  {page_url} → {len(page_items)} 份")
        items.extend(page_items)

    # 多頁去重（同一份表格可能出現在兩個頁面）
    # 重複時取「比較專屬」的那個分類：官網常有「保單管理」頁順便列出索償表，
    # 先到先得會讓索償表變成保單管理。越靠前越專屬。
    rank = {c: i for i, c in enumerate(
        ["稅務申報", "保費繳付", "投資相連", "團體保險", "一般保險", "賠償", "保單管理"])}

    def specificity(cat: str) -> int:
        return rank.get(cat, len(rank))

    uniq: dict[str, dict] = {}
    for it in items:
        cur = uniq.get(it["url"])
        if cur is None:
            uniq[it["url"]] = it
        elif specificity(it["category"]) < specificity(cur["category"]):
            cur["category"] = it["category"]
    items = list(uniq.values())

    if args.limit:
        items = items[: args.limit]

    if not items:
        reason = "；".join(errors) if errors else "頁面正常但一個 PDF 連結都沒有（官網可能改版）"
        print(f"  ⚠ 這次沒抓到任何表格，沿用舊資料 {len(old)} 份")
        print(f"     原因：{reason}")
        return old, {"company": company, "name": name, "ok": False, "count": len(old),
                     "error": reason}

    entries, failed, changed, new = [], 0, 0, 0
    for i, it in enumerate(items, 1):
        fid = form_id(it["url"])
        prev = prev_forms.get(fid)
        entry = dict(prev) if prev else {"id": fid, "first_seen": today, "last_changed": today}
        entry.update({
            "company": company, "company_name": name, "category": it["category"],
            "title": it["title"], "url": it["url"], "filename": filename_of(it["url"]),
        })

        if not prev:
            new += 1

        if args.no_download:
            entry["last_checked"] = today
            if not entry.get("sha256"):
                entry["sha256"] = None
                entry["error"] = "本次未檢驗版本（--no-download）"
        else:
            try:
                digest, size = digest_of(session, it["url"])
                entry.update({"sha256": digest, "size": size, "last_checked": today})
                entry.pop("error", None)
                if prev and prev.get("sha256") and prev["sha256"] != digest:
                    entry["last_changed"] = today
                    changed += 1
                    print(f"  ↻ 改版：{it['title'][:40]}")
            except Exception as e:                   # noqa: BLE001
                failed += 1
                entry["error"] = str(e)[:180]
                entry.setdefault("sha256", None)
                entry.setdefault("size", 0)
                entry["last_checked"] = today
                print(f"  ✗ 下載失敗：{it['title'][:36]} — {str(e)[:60]}")
            time.sleep(args.delay)

        entries.append(entry)
        if i % 20 == 0:
            print(f"  … {i}/{len(items)}")

    # 頁面抓不到 = 整家瞎了，算失敗。
    # 零星幾份 PDF 下載不到（官網自己把檔案刪了、CDN 回 422）不算整家失敗，
    # 那幾筆會帶著自己的 error 留在清單裡，由 check_sources.py 匯總。
    ok = not errors and failed < len(entries)
    if failed:
        print(f"  ⚠ {failed}/{len(entries)} 份 PDF 下載失敗（單筆記錄已標註，不影響整家狀態）")
    if args.limit:
        # --limit 只處理前 N 份，其餘的根本沒去看，不能算「下架」
        print(f"  合計 {len(entries)} 份（新增 {new}、改版 {changed}、失敗 {failed}）"
              f"　※ --limit {args.limit}：其餘 {len(old) - len(entries)} 份本次未檢查")
    else:
        removed = [f for f in old if f["id"] not in {e["id"] for e in entries}]
        print(f"  合計 {len(entries)} 份（新增 {new}、改版 {changed}、失敗 {failed}、下架 {len(removed)}）")

    fell_back = [e["title"] for e in entries
                 if e["category"] == FALLBACK_CATEGORY and e["url"] not in explicit]
    if fell_back:
        print(f"  ⚠ {len(fell_back)} 份歸不到具體分類，落入「{FALLBACK_CATEGORY}」：")
        for t in fell_back[:6]:
            print(f"      - {t[:44]}")
        if len(fell_back) > 6:
            print(f"      …另有 {len(fell_back) - 6} 份")

    return entries, {"company": company, "name": name, "ok": ok,
                     "count": len(entries), "error": "; ".join(errors) or None}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="抓取官網表格，輸出 docs/forms.json")
    p.add_argument("--company", action="append", help="只抓指定公司代碼（可重複）")
    p.add_argument("--limit", type=int, default=0, help="每家只處理前 N 份（除錯用）")
    p.add_argument("--no-download", action="store_true", help="不算 sha256，只更新清單")
    p.add_argument("--delay", type=float, default=0.3, help="每份之間的間隔秒數")
    p.add_argument("--dry-run", action="store_true", help="只印結果，不寫檔")
    p.add_argument("--prune", action="store_true", help="移除 sources.json 未設定的公司")
    args = p.parse_args(argv)

    sources = load_json(SOURCES_FILE, [])
    if not sources:
        print(f"找不到來源設定：{SOURCES_FILE}")
        return 1
    bad = bad_category_values(sources)
    if bad:
        print("✗ sources.json 有分類值不在 7 個枚舉內（會被靜默降級成「一般保險」）：")
        for b in bad:
            print("   " + b)
        print("  可用分類：" + "、".join(CATEGORIES))
        return 1
    if args.company:
        wanted = {c.upper() for c in args.company}
        sources = [s for s in sources if s["company"].upper() in wanted]
        if not sources:
            print(f"sources.json 沒有這些公司：{', '.join(args.company)}")
            return 1

    previous = load_json(DATA_FILE, {}) or {}
    prev_forms = {f["id"]: f for f in previous.get("forms", [])}
    prev_sources = {s["company"]: s for s in previous.get("sources", [])}
    today = today_str()

    session = requests.Session()
    forms, statuses = [], []
    for source in sources:
        print(f"== {source['name']}（{source['company']}）")
        entries, status = scrape_company(session, source, prev_forms, today, args)
        forms.extend(entries)
        statuses.append(status)

    # 沒被處理的公司（例如只抓 AIA）沿用上一次的資料與狀態
    processed = {s["company"] for s in sources}
    if not args.prune:
        for f in previous.get("forms", []):
            if f["company"] not in processed:
                forms.append(f)
        for code, s in prev_sources.items():
            if code not in processed:
                statuses.append(s)

    order = {c: i for i, c in enumerate(CATEGORIES)}
    forms.sort(key=lambda f: (f["company"], order.get(f["category"], 99), f["title"]))
    statuses.sort(key=lambda s: s["company"])

    # 每家公司「第一次被收錄」的日期：前端靠它把新公司上線當天的表格排除在「新版」之外
    company_baseline = dict(previous.get("company_baseline") or {})
    for code in processed:
        if code in company_baseline:
            continue
        seen = [f["first_seen"] for f in forms if f["company"] == code]
        company_baseline[code] = min(seen) if seen else today

    out = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now().strftime("%Y-%m-%d %H:%M"),
        "baseline_date": previous.get("baseline_date") or today,
        "company_baseline": company_baseline,
        "sources": statuses,
        "forms": forms,
    }

    print(f"\n共 {len(forms)} 份，{len(statuses)} 家；"
          f"失敗的公司：{[s['company'] for s in statuses if not s['ok']]}")

    if args.dry_run:
        for f in forms[:10]:
            print(f"  [{f['company']}/{f['category']}] {f['title'][:44]}  {f.get('sha256') and f['sha256'][:8]}")
        print("（--dry-run，未寫檔）")
        return 0

    if args.limit:
        # --limit 產出的清單是殘缺的：寫進去會把其餘表格當成下架刪掉
        print("\n✗ 拒絕寫檔：--limit 只用來檢查解析結果，會把沒處理到的表格當成下架刪掉。")
        print("  想真的更新資料，去掉 --limit 再跑一次（或加 --dry-run 只看結果）。")
        return 2

    write_json(DATA_FILE, out)
    print(f"已寫入 {DATA_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
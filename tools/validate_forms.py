#!/usr/bin/env python3
"""驗證 docs/forms.json 是否符合 S0 資料契約（只用標準庫）。

用法：
    python tools/validate_forms.py
    python tools/validate_forms.py docs/forms.json
    python tools/validate_forms.py --strict-id      # 另檢查 id 是否等於 sha1(url)[:12]

S0 的假資料用的是佔位 id，此時不要開 --strict-id；
S2 接上真爬蟲後，CI 應該用 --strict-id 跑一次。

退出碼：0 = 通過（可能有提醒）；1 = 有錯誤。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "docs" / "forms.json"

# 唯一的 7 個分類，其他一律不合法
CATEGORIES = ["賠償", "保單管理", "保費繳付", "稅務申報", "投資相連", "一般保險", "團體保險"]

FORM_FIELDS = [
    "id", "company", "company_name", "category", "title", "url",
    "filename", "sha256", "size", "first_seen", "last_changed", "last_checked",
]
SOURCE_FIELDS = ["company", "name", "ok", "count"]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^[0-9a-f]{12}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def parse_date(value):
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise ValueError(f"日期格式應為 YYYY-MM-DD：{value!r}")
    return datetime.date.fromisoformat(value)


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, where, msg):
        self.errors.append(f"  ✗ {where}：{msg}")

    def warn(self, where, msg):
        self.warnings.append(f"  ! {where}：{msg}")


def form_id(url: str) -> str:
    return hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:12]


def validate(path: Path, strict_id: bool = False) -> tuple[Report, dict]:
    r = Report()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        r.error(str(path), "找不到檔案")
        return r, {}

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        r.error(str(path), f"不是合法 JSON：{e}")
        return r, {}

    if not isinstance(data, dict):
        r.error("根節點", "必須是物件 {…}")
        return r, {}

    # ---- 頂層 ----
    if data.get("schema_version") != 1:
        r.error("schema_version", f"應為整數 1，實際 {data.get('schema_version')!r}")

    try:
        datetime.datetime.strptime(data.get("generated_at", ""), "%Y-%m-%d %H:%M")
    except Exception:
        r.error("generated_at", f"格式應為 YYYY-MM-DD HH:MM，實際 {data.get('generated_at')!r}")

    try:
        parse_date(data.get("baseline_date"))
    except ValueError as e:
        r.error("baseline_date", str(e))

    if "company_baseline" in data and not isinstance(data["company_baseline"], dict):
        r.error("company_baseline", "若有此欄位必須是物件")

    # ---- sources ----
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        r.error("sources", "必須是非空陣列")
        sources = []

    companies = {}
    for i, s in enumerate(sources):
        where = f"sources[{i}]"
        if not isinstance(s, dict):
            r.error(where, "必須是物件")
            continue
        missing = [k for k in SOURCE_FIELDS if k not in s]
        if missing:
            r.error(where, "缺少欄位：" + "、".join(missing))
            continue
        code = s["company"]
        if not isinstance(code, str) or not code.strip():
            r.error(where, "company 必須是非空字串")
            continue
        if code in companies:
            r.error(where, f"公司代碼重複：{code}")
        companies[code] = s
        if not isinstance(s["ok"], bool):
            r.error(f"{where}({code})", "ok 必須是 true / false")
        if not isinstance(s["count"], int) or s["count"] < 0:
            r.error(f"{where}({code})", "count 必須是非負整數")
        if s["ok"] is False and not s.get("error"):
            r.warn(f"{where}({code})", "ok=false 但沒有 error 說明")

    # ---- forms ----
    forms = data.get("forms")
    if not isinstance(forms, list):
        r.error("forms", "必須是陣列")
        return r, data

    seen_ids = set()
    per_company = {}
    per_category = {}

    for i, f in enumerate(forms):
        where = f"forms[{i}]"
        if not isinstance(f, dict):
            r.error(where, "必須是物件")
            continue

        tag = f"{where}({f.get('company', '?')}／{str(f.get('title', ''))[:22]})"
        missing = [k for k in FORM_FIELDS if k not in f]
        if missing:
            r.error(tag, "缺少欄位：" + "、".join(missing))
            continue

        fid = f["id"]
        if not ID_RE.match(str(fid)):
            r.error(tag, f"id 必須是 12 位小寫 hex（sha1(url)[:12]），實際 {fid!r}")
        if fid in seen_ids:
            r.error(tag, f"id 重複：{fid}")
        seen_ids.add(fid)

        if f["company"] not in companies:
            r.error(tag, f"company {f['company']!r} 不在 sources 裡")
        per_company[f["company"]] = per_company.get(f["company"], 0) + 1

        if f["category"] not in CATEGORIES:
            r.error(tag, f"category 不在 7 個枚舉內：{f['category']!r}")
        per_category[f["category"]] = per_category.get(f["category"], 0) + 1

        if not str(f["title"]).strip():
            r.error(tag, "title 不可為空")
        if not str(f["url"]).startswith("https://"):
            r.error(tag, "url 必須是絕對 https 網址")
        elif strict_id and str(fid) != form_id(f["url"]):
            r.error(tag, f"id 與 sha1(url)[:12] 不符，應為 {form_id(f['url'])}")
        if not str(f["filename"]).strip():
            r.error(tag, "filename 不可為空")

        sha = f["sha256"]
        if sha is not None and not SHA_RE.match(str(sha)):
            r.error(tag, "sha256 必須是 64 位小寫 hex 或 null")
        if sha is None and not f.get("error"):
            r.warn(tag, "sha256 為 null 但沒有 error 說明")

        if not isinstance(f["size"], int) or f["size"] < 0:
            r.error(tag, "size 必須是非負整數")

        try:
            d = {k: parse_date(f[k]) for k in ("first_seen", "last_changed", "last_checked")}
        except ValueError as e:
            r.error(tag, str(e))
            continue
        if not (d["first_seen"] <= d["last_changed"] <= d["last_checked"]):
            r.error(tag, "日期順序應為 first_seen ≤ last_changed ≤ last_checked")

    # ---- 交叉檢查 ----
    for code, s in companies.items():
        actual = per_company.get(code, 0)
        if s.get("count") != actual:
            r.warn(f"sources[{code}]", f"count={s.get('count')} 與實際收錄 {actual} 份不一致")

    return r, {"data": data, "companies": companies,
               "per_company": per_company, "per_category": per_category}


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("-")]
    strict = "--strict-id" in argv[1:]
    path = Path(args[0]) if args else DEFAULT
    report, info = validate(path, strict_id=strict)

    data = info.get("data", {})
    print(f"檔案：{path}" + ("（strict-id）" if strict else ""))
    print(f"schema_version={data.get('schema_version')}  generated_at={data.get('generated_at')}")

    if info:
        per_company = info["per_company"]
        print(f"公司 {len(info['companies'])} 家、表格 {sum(per_company.values())} 份")
        if per_company:
            print("  每家公司：" + "、".join(f"{k} {v}" for k, v in sorted(per_company.items())))
        if info["per_category"]:
            print("  每個分類：" + "、".join(f"{k} {v}" for k, v in info["per_category"].items()))
        unused = [c for c in CATEGORIES if c not in info["per_category"]]
        if unused:
            print("  尚未使用：" + "、".join(unused))

    if report.warnings:
        print(f"\n提醒 {len(report.warnings)} 項：")
        print("\n".join(report.warnings))

    if report.errors:
        print(f"\n錯誤 {len(report.errors)} 項：")
        print("\n".join(report.errors))
        print("\n結果：不通過")
        return 1

    print("\n結果：通過")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
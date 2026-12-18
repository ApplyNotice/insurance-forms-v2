#!/usr/bin/env python3
"""把官網 HTML 存進 scraper/fixtures/，當回歸測試的樣本。

用法：
    python tools/save_fixture.py --company AIA
    python tools/save_fixture.py --company AIA --dry-run    # 只印會存什麼

什麼時候用：
  - 加一家新公司（S5）：先把它的頁面存成 fixture，再寫測試
  - 官網改版、測試紅了：先確認是官網變了，再重存 fixture 並檢視測試期望值

檔名規則：<公司代碼小寫>-<網址最後一段>.html，同一頁面多次存會覆蓋。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "scraper" / "sources.json"
FIXTURES = ROOT / "scraper" / "fixtures"


def _load_scrape():
    spec = importlib.util.spec_from_file_location("scrape", ROOT / "scraper" / "scrape.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture_name(company: str, page_url: str, index: int, total: int) -> str:
    slug = page_url.rstrip("/").rsplit("/", 1)[-1] or "index"
    slug = "".join(c for c in slug if c.isalnum() or c in "-_").lower() or "index"
    suffix = "" if total == 1 else f"-{index + 1}"
    return f"{company.lower()}-{slug}{suffix}.html"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="存官網 HTML 快照到 scraper/fixtures/")
    p.add_argument("--company", required=True, help="公司代碼，例如 AIA")
    p.add_argument("--dry-run", action="store_true", help="只印不存")
    args = p.parse_args(argv)

    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    picked = [s for s in sources if s["company"].upper() == args.company.upper()]
    if not picked:
        print(f"sources.json 沒有這家公司：{args.company}")
        return 1
    source = picked[0]
    scrape = _load_scrape()
    session = requests.Session()
    FIXTURES.mkdir(parents=True, exist_ok=True)

    pages = source["pages"]
    for i, page in enumerate(pages):
        url = page["url"] if isinstance(page, dict) else page
        name = fixture_name(source["company"], url, i, len(pages))
        if args.dry_run:
            print(f"（不會存）{name}  ← {url}")
            continue
        print(f"抓取 {url}")
        html = scrape.fetch_page(session, url)
        out = FIXTURES / name
        out.write_text(html, encoding="utf-8")
        items = scrape.extract(html, url, source)
        print(f"  → {out.relative_to(ROOT)}（{out.stat().st_size / 1024:.0f} KB，解析出 {len(items)} 份）")

    if not args.dry_run:
        print("\n提醒：fixture 存好後跑一次 pytest，確認解析結果與你預期一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

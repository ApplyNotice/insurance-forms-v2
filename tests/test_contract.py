"""S3 契約測試：forms.json 要符合 S0 契約，sources.json 的分類值要合法。

這兩件事壞掉時不會有例外、不會有紅字，只會靜靜地產生錯資料，
所以必須用測試擋住。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FORMS = ROOT / "docs" / "forms.json"
SOURCES = ROOT / "scraper" / "sources.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validator = _load("validate_forms", ROOT / "tools" / "validate_forms.py")
scrape = _load("scrape", ROOT / "scraper" / "scrape.py")


def test_forms_json_通過契約驗證():
    """用 --strict-id 的規則跑一次，任何錯誤都算失敗。"""
    report, info = validator.validate(FORMS, strict_id=True)
    assert not report.errors, "契約錯誤：\n" + "\n".join(report.errors)
    assert info["data"]["schema_version"] == 1


def test_forms_json_沒有警告():
    """警告代表資料形狀不對（例如 ok=false 卻沒有 error），不該留著。"""
    report, _ = validator.validate(FORMS, strict_id=True)
    assert not report.warnings, "警告：\n" + "\n".join(report.warnings)


def test_sources_分類值都是七個枚舉之一():
    """回歸：「保費繳納」不是枚舉值，會被靜默降級成「一般保險」。"""
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    assert scrape.bad_category_values(sources) == []


def test_壞的分類值會被偵測到():
    """守衛本身要有測試，否則它哪天被刪掉也沒人知道。"""
    bad = [{"company": "X", "path_categories": {"/a/": "保費繳納"}}]
    assert scrape.bad_category_values(bad) != []


def test_每家公司都有_baseline():
    """company_baseline 缺一家，那家的表格就會全被標成「新版」。"""
    data = json.loads(FORMS.read_text(encoding="utf-8"))
    baseline = data.get("company_baseline") or {}
    companies = {s["company"] for s in data["sources"]}
    missing = companies - set(baseline)
    assert not missing, f"這些公司缺 company_baseline：{missing}"


def test_沒有重複_id():
    data = json.loads(FORMS.read_text(encoding="utf-8"))
    ids = [f["id"] for f in data["forms"]]
    assert len(ids) == len(set(ids))

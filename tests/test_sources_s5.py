"""S5 回歸測試：鎖住 AXA / CTF / PRU / FWD 四家的解析行為。

四家頁面結構差很多，這裡專門測「跟 AIA 不一樣」的那幾條路徑：

  AXA  下載按鈕排在標題連結前面 → 靠 title_from_previous 補名字
       頁面混著說明書／小冊子     → 靠 require_form_word 濾掉
  CTF  分類靠 category_map（官網叫「繳付服務」，枚舉叫「保費繳付」）
  PRU  表格是 <tr><td>名稱</td><td><a>下載表格</a></td></tr>
       分類標題在 h3.cmp-tabs__tabpanel-title → category_heading_class
  FWD  整頁 DOM 沒有任何 PDF 連結，清單全在 __NEXT_DATA__ 的 JSON 裡
       → 用手做的小 HTML 直接測 payload_html()

fixture 是官網快照，官網改版後要用 tools/save_fixture.py 重存再核對期望值。
"""
from __future__ import annotations

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "scraper" / "fixtures"
SOURCES = ROOT / "scraper" / "sources.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scrape = _load("scrape", ROOT / "scraper" / "scrape.py")


@pytest.fixture(scope="module")
def sources() -> dict[str, dict]:
    return {s["company"]: s for s in json.loads(SOURCES.read_text(encoding="utf-8"))}


def _extract(source: dict, fixture: str, page_url: str, category: str | None = None) -> list[dict]:
    path = FIXTURES / fixture
    assert path.exists(), f"找不到 fixture：{path}"
    items = scrape.extract(path.read_text(encoding="utf-8"), page_url, source)
    if category:
        for item in items:
            item["category"] = category
    return items


# ------------------------------------------------------------------ AXA

@pytest.fixture(scope="module")
def axa(sources):
    return _extract(
        sources["AXA"],
        "axa-medical.html",
        "https://www.axa.com.hk/zh/downloads/medical/details",
        "賠償",
    )


def test_axa_單頁份數(axa):
    """醫療保險這一頁 45 份。數字變了先查是官網改版還是解析壞了。"""
    assert len(axa) == 45


def test_axa_標題不是下載(axa):
    """「下載」按鈕不能當標題 —— 這是 title_from_previous 存在的理由。"""
    bad = [i for i in axa if scrape.is_generic(i["title"])]
    assert not bad, [i["title"] for i in bad[:3]]


def test_axa_沒有混進說明書(axa):
    """require_form_word 要擋掉產品說明書、小冊子、單張這類非表格文件。"""
    leaked = [i["title"] for i in axa if any(w in i["title"] for w in ("說明書", "小冊子", "單張"))]
    assert not leaked, leaked[:3]


def test_axa_分類都在枚舉內(axa):
    assert not scrape.bad_category_values(axa)


# ------------------------------------------------------------------ CTF

@pytest.fixture(scope="module")
def ctf(sources):
    return _extract(
        sources["CTF"],
        "ctf-download.html",
        "https://www.ctflife.com.hk/tc/support/download",
    )


def test_ctf_份數(ctf):
    assert len(ctf) == 37


def test_ctf_繳付服務翻成保費繳付(ctf):
    """category_map 把官網的「繳付服務」翻成統一枚舉「保費繳付」。"""
    cats = Counter(i["category"] for i in ctf)
    assert cats["保費繳付"] == 5, cats
    assert "繳付服務" not in cats


def test_ctf_分類都在枚舉內(ctf):
    assert not scrape.bad_category_values(ctf)


# ------------------------------------------------------------------ PRU

@pytest.fixture(scope="module")
def pru(sources):
    return _extract(
        sources["PRU"],
        "pru-download-library.html",
        "https://www.prudential.com.hk/tc/claims-and-services/tools/download-library/",
    )


def test_pru_份數(pru):
    assert len(pru) == 102


def test_pru_標題取自同列的_td(pru):
    """PRU 的連結文字是「下載表格」，真名在左邊那一格。"""
    assert all(not scrape.is_generic(i["title"]) for i in pru)
    assert all(len(i["title"]) >= 4 for i in pru)


def test_pru_分類來自_tabpanel_標題(pru):
    """如果 category_heading_class 失效，102 份會全部落在同一個分類。"""
    cats = Counter(i["category"] for i in pru)
    assert len(cats) > 1, cats
    assert cats["賠償"] == 59, cats
    assert not scrape.bad_category_values(pru)


# ------------------------------------------------------------------ FWD

def test_fwd_從_next_data_取出連結():
    """FWD 的 DOM 上一個 PDF 連結都沒有，全在 JSON 裡。"""
    html = """
    <html><body><div id="root"></div>
    <script id="__NEXT_DATA__" type="application/json">
    {"props":{"pageProps":{"rows":[
      {"content":"<a href='https://example.com/a/%E4%BF%9D%E8%B2%BB.pdf'>保費繳付特別安排申請書</a>"},
      {"content":"<p>沒有連結的文字</p>"},
      {"content":"<a href='https://example.com/b/claim-form.pdf'>索償申請表</a>"}
    ]}}}
    </script></body></html>
    """
    source = {"company": "FWD", "json_payload": "__NEXT_DATA__"}
    items = scrape.extract(html, "https://www.fwd.com.hk/zh/support/", source)
    assert len(items) == 2
    assert {i["title"] for i in items} == {"保費繳付特別安排申請書", "索償申請表"}


def test_fwd_沒有_next_data_時照常解析():
    html = "<html><body><a href='/x/form.pdf'>表格</a></body></html>"
    source = {"company": "FWD", "json_payload": "__NEXT_DATA__"}
    items = scrape.extract(html, "https://www.fwd.com.hk/zh/support/", source)
    assert len(items) == 1

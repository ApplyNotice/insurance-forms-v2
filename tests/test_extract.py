"""S3 回歸測試：鎖住 AIA 那一頁的解析行為。

fixture = 官網 HTML 的快照（scraper/fixtures/aia-forms-individuals.html）。
這組測試通過，代表「抓到幾份、標題怎麼取、分類怎麼落」沒有被改壞。

官網改版後 fixture **不會自己更新**。那時要：
  1. 重新存一份 fixture
  2. 看 diff，確認是「官網真的變了」還是「我們的程式壞了」
  3. 前者才更新下面的期望值，並在 commit message 說明
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "scraper" / "fixtures" / "aia-forms-individuals.html"
SOURCES = ROOT / "scraper" / "sources.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scrape = _load("scrape", ROOT / "scraper" / "scrape.py")


@pytest.fixture(scope="module")
def source() -> dict:
    return json.loads(SOURCES.read_text(encoding="utf-8"))[0]


@pytest.fixture(scope="module")
def items(source) -> list[dict]:
    assert FIXTURE.exists(), f"找不到 fixture：{FIXTURE}"
    html = FIXTURE.read_text(encoding="utf-8")
    return scrape.extract(html, source["pages"][0], source)


# ---------------------------------------------------------------- 數量與形狀

def test_表格份數(items):
    """官網當天有 178 份。數字變了先查是官網改版還是解析壞了。"""
    assert len(items) == 178


def test_沒有重複網址(items):
    urls = [i["url"] for i in items]
    assert len(urls) == len(set(urls))


def test_全部是_https_的_pdf(items):
    for i in items:
        assert i["url"].startswith("https://"), i["url"]
        assert ".pdf" in i["url"].lower(), i["url"]


def test_排除範本表格(items):
    """sources.json 的 exclude 有 "sample"，範本表格不該被收錄。"""
    assert not [i for i in items if "sample" in i["url"].lower()]


# ---------------------------------------------------------------- 標題

def test_標題都非空且不是雜訊(items):
    bad = ("下載", "下載表格", "PDF", "Download", "按此下載")
    for i in items:
        t = i["title"].strip()
        assert t, f"空標題：{i['url']}"
        assert t not in bad, f"標題是雜訊：{t} <- {i['url']}"


def test_標題不含新視窗字樣(items):
    for i in items:
        assert "new a new tab" not in i["title"].lower()
        assert "在新視窗開啟" not in i["title"]


def test_繁簡版本標題可區分(items):
    """「– 簡體中文」不能從標題被剝掉，否則繁簡兩份表格同名，使用者分不出。"""
    simp = [i for i in items if "簡體中文" in i["title"]]
    trad = [i for i in items if "繁體中文" in i["title"]]
    assert len(simp) >= 1 and len(trad) >= 1
    assert not {i["title"] for i in simp} & {i["title"] for i in trad}


def test_指定表格的標題(items):
    """用 id 定位（id = sha1(url)[:12]，與網址一一對應）。"""
    by_id = {scrape.form_id(i["url"]): i for i in items}
    assert by_id["0daca69b6a3b"]["title"].startswith("一型青少年脊髓性肌肉萎縮症")


# ---------------------------------------------------------------- 分類

def test_分類分佈(items):
    dist = {}
    for i in items:
        dist[i["category"]] = dist.get(i["category"], 0) + 1
    assert dist == {"賠償": 130, "保單管理": 39, "保費繳付": 9}, dist


def test_分類都在七個枚舉內(items):
    for i in items:
        assert i["category"] in scrape.CATEGORIES, i["category"]


def test_澳門轉帳授權書歸保費繳付(items):
    """回歸：這 6 份曾因 sources.json 把分類寫成「保費繳納」而掉進「一般保險」。"""
    target = [i for i in items if "premium-payment-channels/autopay/PTA054006.0418_r1" in i["url"]]
    assert len(target) == 1
    assert target[0]["category"] == "保費繳付"


def test_索償表格歸賠償(items):
    target = [i for i in items if "/form-individual/claims/" in i["url"]]
    assert target
    for i in target:
        assert i["category"] == "賠償", f"{i['title']} -> {i['category']}"


def test_壞的分類值不會外洩到輸出():
    """就算 sources.json 寫了「保費繳納」這種非枚舉值，輸出也必須落在 7 個枚舉內。

    這一條是 category_of 裡那個 `name in CATEGORIES` 檢查的守衛測試：
    沒有它，錯字會原封不動寫進 forms.json，前端分組就多出一個不存在的分類。
    """
    from bs4 import BeautifulSoup

    bad_source = {"path_categories": {"/x/": "保費繳納"}}
    soup = BeautifulSoup('<a href="/x/a.pdf">表格</a>', "html.parser")
    a = soup.find("a")
    url = "https://example.com/x/a.pdf"
    assert scrape.category_of(a, url, bad_source) in scrape.CATEGORIES


# ---------------------------------------------------------------- id

def test_id_是十二位小寫_hex(items):
    import re
    for i in items:
        fid = scrape.form_id(i["url"])
        assert re.fullmatch(r"[0-9a-f]{12}", fid), fid


def test_id_只取決於網址():
    url = "https://www.aia.com.hk/a.pdf"
    assert scrape.form_id(url) == scrape.form_id(url + "  ")  # 前後空白不影響
    assert scrape.form_id(url) != scrape.form_id(url + "x")

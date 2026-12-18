# 保險表格查詢 v2（重寫版）

從零重寫的骨架。**不含** Telegram（通知＋機器人）與內部文件加密檔案庫，只保留核心：
**爬蟲 → `docs/forms.json` → 靜態網站 → 每日排程**。

原專案（`insurance-forms-main`）保留作參考，對應關係見各節。

---

## 目前狀態（S4：每天自動更新）

| 有了 | 還沒有 |
|---|---|
| `docs/forms.json`：**AIA 178 份真實表格** + 3 筆示範資料，全部通過 `--strict-id` | 其餘 7 家來源（S5） |
| `scraper/scrape.py`：純 requests + bs4，逐份下載算 sha256，偵測改版 | 依服務查找（S6） |
| `docs/index.html` + `style.css` + `app.js`：公司／分類篩選、搜尋、卡片、新版徽章、失敗橫幅 | 收藏、路由、PWA、深淺色開關（S7） |
| `tests/`：**21 個測試**（解析行為 + 資料契約），fixture 是官網 HTML 快照 | 公司 logo、`manifest`、Service Worker（S7） |
| `tools/validate_forms.py`：契約驗證器（0 錯 0 警） | |
| `.github/workflows/update.yml`：每天 06:17 HKT 自動跑測試、爬蟲、驗證、commit | |
| git 倉庫與第一個基線 commit | |

```
insurance-forms-v2/
├── .github/workflows/
│   └── update.yml            # 每天 06:17（HKT）跑 pytest → 爬蟲 → 驗證 → commit
├── requirements.txt          # requests / beautifulsoup4，版本已鎖
├── requirements-dev.txt      # 再加上 pytest
├── pytest.ini                # testpaths = tests
├── .gitattributes            # 統一 LF 換行，避免 Windows 的 CRLF 影響 CI
├── scraper/
│   ├── sources.json          # 要抓哪幾家、怎麼抓
│   ├── scrape.py             # 抓清單 → 下載算 sha256 → 跟舊資料對比 → 寫 forms.json
│   └── fixtures/             # 官網 HTML 快照（aia-forms-individuals.html）
├── tests/
│   ├── test_extract.py       # 解析行為：178 份、標題、分類、id
│   └── test_contract.py      # forms.json 契約、sources.json 分類值
├── docs/                     # ← 這個目錄就是線上網站，不要放雜物
│   ├── index.html            # 只有骨架與語意標籤（沒有內聯 CSS/JS）
│   ├── style.css             # 樣式：三層表面 + 深藍/金雙色，自動跟隨系統深／淺色
│   ├── app.js                # 全部前端邏輯（約 280 行）
│   ├── forms.json            # 表格清單（產物，勿手改）
│   ├── services.json         # S6 的服務映射（現在是空殼）
│   └── logos/                # 檔名 = 公司代碼，例如 AIA.png
├── tools/
│   ├── validate_forms.py     # 契約驗證器
│   ├── check_sources.py      # 列出各公司更新狀態；CI 裡轉成黃色警示
│   ├── save_fixture.py       # 把官網 HTML 存成測試樣本
│   └── form_id.py            # 算 id：sha1(url)[:12]
└── README.md
```

---

## 怎麼跑測試（S3）

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest                    # 全部 21 個，約 0.5 秒
python -m pytest tests\test_extract.py -v    # 看每個測試名稱
```

測試**不連網**：靠 `scraper/fixtures/aia-forms-individuals.html` 這份 619 KB 的官網快照。所以斷網、官網掛掉、被官網封 IP，測試都照樣能跑。

**它擋得住什麼**（都實測過，故意改壞會紅）：

| 改壞什麼 | 哪個測試會紅 |
|---|---|
| 把「– 簡體中文」從標題剝掉 | `test_繁簡版本標題可區分` |
| 分類不檢查枚舉、直接把錯字寫進輸出 | `test_壞的分類值不會外洩到輸出` |
| 解析少抓幾份（官網改版或選擇器壞了） | `test_表格份數` |
| 分類落點漂移（例如 6 份轉帳授權書跑到「一般保險」） | `test_分類分佈`、`test_澳門轉帳授權書歸保費繳付` |
| 有人手改 `forms.json` | `test_forms_json_通過契約驗證` |

**測試紅了怎麼判斷**：先看是「官網真的改版」還是「程式壞了」。

```powershell
python tools\save_fixture.py --company AIA    # 重存一份快照
python -m pytest -v                            # 對照哪幾條紅
```

只有確認官網真的變了，才更新測試裡的期望值，並在 commit 說明原因。**不要為了讓測試變綠而改期望值**——那等於把體溫計調低來退燒。

---

## 怎麼跑爬蟲（S2）

```powershell
cd C:\Users\MY\Desktop\jason\TEST\insurance-forms-v2
python -m pip install -r requirements.txt

python scraper\scrape.py --company AIA --limit 3 --dry-run   # 先看 3 筆，不寫檔
python scraper\scrape.py --company AIA                       # 正式抓，寫入 docs/forms.json
python tools\validate_forms.py --strict-id                   # 每次寫完都驗一次
```

| 參數 | 用途 |
|---|---|
| `--company AIA` | 只抓一家；其餘公司沿用上一次的資料與狀態（不傳就抓 `sources.json` 全部） |
| `--limit N` | 每家只處理前 N 份，除錯用。**只能配 `--dry-run`**：不帶的話程式會拒絕寫檔（否則沒處理到的表格會被當成下架刪掉） |
| `--no-download` | 只更新清單不抓 PDF，約 5 秒；拿不到新版本，算不出改版 |
| `--delay 0.3` | 每份之間的間隔秒數，對官網客氣一點 |
| `--dry-run` | 只印結果不寫檔 |
| `--prune` | 把 `sources.json` 未設定的公司從 `forms.json` 移除（預設是保留） |

**分類值必須是那 7 個枚舉之一**。`sources.json` 的 `path_categories`／`category_map` 若寫成「保費繳納」（而枚舉是「保費繳付」），程式會在開跑前就報錯退出——早期版本會靜默降級成「一般保險」，6 份澳門自動轉帳授權書就是這樣被錯分的。

**第一次跑會發生什麼**：所有表格都是 `first_seen = last_changed = 今天`，所以**不會出現任何「新版」徽章**——沒有歷史可比。第二次之後才看得出改版。這是正常的，不是 bug。

**改版是怎麼被發現的**：只有 `sha256` 變了才算改版（`last_changed` 才會動）。所以官網若只換檔名不改內容，不算改版；內容改了但網址也換了，會被當成「一份新的表格」，這是這個 id 設計的已知代價。

**單份失敗的處理**：任何一份下載失敗，這家公司這次就 `ok: false` 並在 `sources[].error` 說明，但**其餘 177 份照樣收錄**，前端會顯示警告橫幅。原專案只在「失敗超過一半」才報錯，會讓個別壞掉的表格永遠沒人知道。

---

## 怎麼打開 S1 的網站

```powershell
cd C:\Users\MY\Desktop\jason\TEST\insurance-forms-v2\docs
python -m http.server 8765
```

打開 `http://127.0.0.1:8765/`（直接雙擊 `index.html` 不行，`fetch` 會被 `file://` 擋住）。

應該看到：

- **沒有**頂部黃色警告。那三家（AXA／CTF／HSBC）只是 S0 示範資料，不算「更新失敗」，所以只在頁尾寫「尚未接入自動更新」
- 公司 chip：全部 181／近期更新／友邦 AIA 178／安盛 AXA 1／周大福 CTF 1／滙豐 HSBC 1
- 點 AXA → 卡片副標會出現灰色「示範資料」小標
- 選了公司後，列表上方出現「分類」一排（AIA 是賠償 130／保單管理 39／保費繳付 9）
- 分組標題右邊有份數；打「fatca」「退保」「醫療」都搜得到；按「開啟 PDF」下載官網原檔

改 `forms.json` 後重新整理即可看到變化，沒有建置步驟。
改了 `style.css` 看不到變化時，按 `Ctrl+F5` 硬刷新（瀏覽器會快取 CSS）。

### 前端結構（三個檔案，各管一件事）

| 檔案 | 只管什麼 | 不要放什麼 |
|---|---|---|
| `index.html` | 語意骨架：`hero`（品牌）／`sticky`（搜尋＋公司 chip＋份數）／`catrow`（分類 chip）／`#list`／`footer` | 文字內容、內聯 CSS/JS |
| `style.css` | 全部外觀。顏色集中在 `:root` 與 `prefers-color-scheme: dark` 兩塊 | 業務邏輯、寫死的份數 |
| `app.js` | 讀 `forms.json`、篩選、排序、產生卡片 HTML | 樣式數值（要用 class） |

`app.js` 只有 5 個可變狀態：`DATA`（整份 JSON）、`company`、`category`、`recentOnly`、`query`。
任何互動都只改這 5 個之一，然後呼叫 `render()` 重畫整個列表——**沒有虛擬 DOM、沒有增量更新**，181 張卡片重畫約 10ms，不值得優化。

改 UI 的安全範圍：

- 只改顏色／間距／圓角 → 只動 `style.css`，`app.js` 不用碰
- 改卡片裡要顯示什麼（例如加「檔案大小」）→ 只動 `app.js` 的 `card()`
- 加新的篩選維度 → 要動三處：`visibleRows()` 的條件、`buildXxxChips()`、`index.html` 加一個容器


---

```jsonc
{
  "schema_version": 1,               // 改語義/刪欄位就 +1；加欄位不動
  "generated_at": "2026-12-12 06:17",// 香港時間
  "baseline_date": "2026-12-12",     // 首次建立基準日
  "company_baseline": {},            // 預留：新公司加入當天不判為「新版」
  "sources": [                       // 每家公司一次抓取的結果
    { "company": "AIA", "name": "友邦 AIA", "ok": true, "count": 2, "error": null }
  ],
  "forms": [
    {
      "id": "a1b2c3d4e5f6",          // sha1(url)[:12]，全局唯一
      "company": "AIA",              // 公司代碼 = logo 檔名 = 跨檔主鍵
      "company_name": "友邦 AIA",
      "category": "賠償",             // 只能是 7 個值之一
      "title": "醫療賠償申請表",
      "url": "https://…pdf",
      "filename": "OPPOSF54.pdf",
      "sha256": "56c3…",             // 內容指紋；下載失敗可為 null
      "size": 1209046,
      "first_seen": "2026-11-24",
      "last_changed": "2026-12-10",  // 只有內容變了才更新 → 驅動「新版」徽章
      "last_checked": "2026-12-12",
      "error": null                  // 選填：單份下載失敗的原因
    }
  ]
}
```

規則（驗證器會檢查）：

- `id = sha1(url)[:12]`、全域唯一；URL 一變 id 就變。
- `category` 只能取下面 7 個值，其他一律不合法。
- `company` 必須在 `sources` 裡存在，且與 `docs/logos/<code>.png` 同名。
- 日期一律 `YYYY-MM-DD`，且 `first_seen ≤ last_changed ≤ last_checked`。
- `sha256` 是 64 位小寫 hex 或 `null`（`null` 時應附 `error`）。
- `sources[].ok=false` 時前端要顯示「可能不是最新」的提示。

> 這 5 筆是**真實存在的表格**（沿用原專案已驗證的 url 與 id），按「開啟」真的會下載到 PDF。
> 因此 `python tools/validate_forms.py --strict-id` 也應該通過：`id` 確實是 `sha1(url)[:12]`。
> 唯一刻意造假的是 **HSBC 的 `sources[].ok=false`**，用來示範「某家公司上次抓取失敗、沿用舊資料」的樣子。

## 統一的分類（只有這 7 個）

| category | 放什麼 | 官網分類怎麼折進來 |
|---|---|---|
| 賠償 | 理賠／索償申請表、醫生報告 | `path_categories` 的 `/claims/`、`category_map` 的「危疾／索償→賠償」 |
| 保單管理 | 退保、受益人、聯絡資料、持有人變更 | 「保單服務 / Policy Service / policy-administration」 |
| 保費繳付 | 自動轉賬、信用卡授權、繳費指示 | 標題命中「直接付款授權／自動轉帳／信用卡」 |
| 稅務申報 | CRS／FATCA 自我證明 | 標題命中「稅務居民／自我證明／FATCA」 |
| 投資相連 | 基金轉換、投資選擇 | 「基金管理／投資」 |
| 一般保險 | 旅遊、家居、意外等非壽險 | 「一般保險」 |
| 團體保險 | 企業／員工福利 | 「僱員福利／團體」 |

強積金／退休計劃（MPF／ORSO）**v1 不收錄**。要收錄時：在 `CATEGORIES` 加第 8 個值，
並同步前端圖示與 `sources.json` 的 `path_categories`。

## `scraper/sources.json` 可用的旋鈕（S5 會用到）

| 鍵 | 作用 |
|---|---|
| `company` / `name` | 公司代碼與顯示名（代碼要和 logo 檔名一致） |
| `pages` | 要抓的頁面；可寫字串，或 `{"url":…, "category":…}` 整頁指定分類 |
| `browser` | 不填＝`requests` 直取；`headless`＝背景瀏覽器；`headed`＝有視窗（需 xvfb） |
| `click` | 瀏覽器模式下要逐一點的分頁（CSS 選擇器） |
| `wait_ms` / `click_wait_ms` | 等待時間 |
| `include` / `exclude` | 網址或標題包含這些字才收／不收（不分大小寫） |
| `path_categories` | 網址含某段字 → 指定分類 |
| `category_map` | 官網分類名 → 統一 category |
| `category_ancestor_class` / `category_heading_class` / `tabpanel_category` | 三種「往上找分類」的策略 |
| `include_categories` | 只保留指定分類（其餘丟掉） |
| `require_form_word` | 標題必須含「表／書／申請…」才收（過濾說明書、小冊子） |
| `title_from_previous` | 最後手段：取連結前面最近的文字當標題 |
| `title_rules` | `[{match, to, from?}]` 依標題關鍵字改分類 |

---

## 怎麼驗收 S0

```powershell
cd C:\Users\MY\Desktop\jason\TEST\insurance-forms-v2
python tools\validate_forms.py
python tools\validate_forms.py --strict-id   # 也應該通過：id = sha1(url)[:12]
```

應該看到「公司 4 家、表格 5 份」，結尾「結果：通過」，並提醒 3 個分類尚未使用。

手動檢查清單：

1. JSON 可解析、`schema_version=1`。
2. 5 筆資料的 `category` 都在 7 個枚舉內、`company` 都在 `sources` 裡。
3. 只有第 1 筆（AIA 醫療證明，`last_changed=2026-12-10`）在 30 天內改版 → 應顯示「新版」；其餘 4 筆不該有。
4. HSBC 的 `sources[].ok=false` → 應觸發頂部「可能不是最新」的警告橫幅。
5. 單份失敗的形態（`sha256: null` + `error`）目前沒有樣本，S1 做 UI 時要能處理；S2 跑真資料就會自然出現。
6. `docs/` 內沒有任何暫存檔、原檔、`.bak`。

## 幾個不能破的約定

1. **`docs/` 就是發布目錄**（GitHub Pages 從這裡發），任何東西放進去等於公開。
2. **`forms.json` 是產物**，不手改。要修標題走 `title_overrides.json` 或 `sources.json` 的規則。
3. **`id` 只能是 `sha1(url)[:12]`**，不用序號、不用 UUID。
4. **分類只用那 7 個值**，官網的分類名在爬蟲裡折掉，不要漏到資料裡。
5. 單份 PDF 下載失敗要**寫進 `error` 並讓 `sources[].ok=false`**（別像舊版只在失敗過半時才報錯）。

---

## 每天自動更新（S4）

### 它每天做什麼

`.github/workflows/update.yml`，香港時間 **06:17**（UTC 22:17）自動執行：

| # | 步驟 | 為什麼 |
|---|---|---|
| 1 | `pip install -r requirements-dev.txt` | 版本已鎖，不會哪天突然壞在依賴升級 |
| 2 | `python -m pytest` | **先跑測試**。解析邏輯改壞了就今天不更新，不要寫壞資料進去 |
| 3 | `python scraper/scrape.py` | 抓官網、算 sha256、比對改版、寫 `docs/forms.json` |
| 4 | `python tools/validate_forms.py --strict-id` | 驗資料契約（分類枚舉、id 格式、日期格式、必填欄位） |
| 5 | `python tools/check_sources.py` | 哪家失敗就在 Actions 頁面掛黃色警示 |
| 6 | `git diff` 有變動才 commit + push | 沒變動就整天不產生 commit，歷史保持乾淨 |

三條刻意設計的規則：

- **一家官網改版不會拖垮全部。** `scrape.py` 對單家公司失敗會寫 `ok:false` 並 exit 0，其他家照常更新完並寫檔。所以「步驟 3 紅燈」代表整個腳本炸了（例如網路斷、套件問題），「步驟 5 黃燈」才是某家公司需要人去修解析規則。
- **`--limit` 不帶 `--dry-run` 會拒絕寫檔（exit 2）。** `--limit 5` 產出的清單只有 5 筆，寫進去會把其餘 173 筆當成「已下架」刪掉。
- **`concurrency` 不取消進行中的工作。** 上一次還在跑時，下一次排隊等，不會互相覆蓋 `forms.json`。

### 要怎麼讓它真的跑起來

1. 在 GitHub 建一個新的空倉庫（**不要**勾「Add a README」）。
2. 本地推上去：

```powershell
cd C:\Users\MY\Desktop\jason\TEST\insurance-forms-v2
git remote add origin https://github.com/<你的帳號>/insurance-forms-v2.git
git push -u origin main
```

3. **必要**：倉庫 → Settings → Actions → General → 最下方 Workflow permissions → 選 **Read and write permissions** → Save。
   不改這個，`git push` 會 403，因為 Actions 預設只有唯讀權限。
4. 倉庫 → Settings → Pages → Source 選 **Deploy from a branch** → Branch `main` / 資料夾 `/docs` → Save。
   網站會出現在 `https://<帳號>.github.io/insurance-forms-v2/`。
5. Actions 頁面 → 左邊「每日更新表格清單」→ 右邊 **Run workflow** 手動跑一次，確認綠燈。

> 私有倉庫的 GitHub Pages 需要 Pro；免費帳號要設成 public 才有網站。

### 不用 GitHub 也能先驗證

本機把 CI 那幾條指令照順序跑一次，結果應該和 Actions 一致：

```powershell
cd C:\Users\MY\Desktop\jason\TEST\insurance-forms-v2
py -3.15 -m pytest
py -3.15 tools\check_sources.py
py -3.15 tools\validate_forms.py --strict-id
```

`check_sources.py` 正常輸出：

```
成功 1 家：友邦 AIA 178
尚未接入 3 家：安盛 AXA、周大福 CTF、滙豐 HSBC
結果：所有已接入的公司都更新成功
```

注意「尚未接入」和「失敗」是兩件不同的事：前者是 S0 留下的示範資料（`error` 以「本次未執行」開頭），不算問題；後者才會讓網站頂部跳警告橫幅，也才會在 Actions 掛黃標。

---

## 接下來

- **S1（已完成）**：`docs/index.html` + `style.css` + `app.js`，公司篩選、搜尋、卡片、新版徽章、失敗橫幅。
- **S2（已完成）**：`scraper/scrape.py` 抓 AIA 178 份，逐份算 `sha256`；改版偵測、`first_seen/last_changed`、`ok=false` 橫幅都在這階段一起做完（原本排在 S3）。
- **S3（已完成）**：`tests/` 21 個測試 + 官網 HTML fixture；`tools/save_fixture.py` 重存快照；已做變異測試確認「改壞會紅」。
- **S4（已完成）**：`update.yml` 每天 06:17（HKT）跑 pytest → 爬蟲 → 契約驗證 → `check_sources.py` → 有變動才 commit；已 `git init` 建立基線。
- **S5**：按難度把來源加到 8 家；每加一家先把 HTML 存進 `scraper/fixtures/`。
- **S6**：`services.json` + 依服務查找。
- **S7**：hash 路由、收藏、PWA、深淺色、分享（用 Web Share／複製，不用 Telegram）。
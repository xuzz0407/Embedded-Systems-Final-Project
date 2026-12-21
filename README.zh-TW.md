# RFID 智慧公車票證系統

**RFID-Based Smart Bus Ticketing and Passenger Management System**

[English](README.md) | 繁體中文

嵌入式系統期末專題（Group 12）。以 Raspberry Pi Pico 2 W 與 MicroPython 實作一台模擬公車的電子票證系統：
乘客刷 RFID 卡上下車，系統依搭乘站數與票種自動計費、更新餘額並保存交易紀錄，
車上以 OLED、LED 與蜂鳴器即時回饋，乘客與站務人員則透過 Pico 自己提供的網頁查詢與管理。

> 本專題為教學原型，不是正式的電子票證或金融系統。卡片 UID 只用來識別模擬帳戶，
> 餘額存在 Pico 上、不寫入實體卡片，也不連接任何真實的扣款服務。

## 目錄

- [系統特色](#系統特色)
- [系統架構](#系統架構)
- [硬體](#硬體)
- [快速開始](#快速開始)
- [使用方式](#使用方式)
- [票價與乘車規則](#票價與乘車規則)
- [設定](#設定)
- [專案結構](#專案結構)
- [測試](#測試)
- [停站策略模擬器](#停站策略模擬器)
- [API 參考](#api-參考)
- [已知限制](#已知限制)
- [團隊](#團隊)

## 系統特色

### 核心功能

| 編號 | 功能 | 說明 |
| --- | --- | --- |
| F1 | RFID 乘客識別 | 讀取卡片 UID（支援 4／7／10 位元組），對應到模擬乘客帳戶 |
| F2 | 上下車管理 | A→E 五站單向路線，每位乘客各自一個乘車狀態機，記錄上車站與下車站 |
| F3 | 自動計費 | 依站差與票種（一般票、學生票）計算車資 |
| F4 | 餘額與交易 | 扣款、模擬儲值、交易紀錄；資料以 JSON 快照存在 Flash，斷電重開後恢復 |
| F5 | OLED 顯示 | 目前站點、刷卡結果、車資、剩餘餘額、載客量與下一站預測 |
| F6 | Web Dashboard | 乘客頁（查餘額與交易）與站務頁（帳戶、交易、儲值、車輛控制、統計） |

### 創新功能

- **自動行駛**：開機預設自動模式。每站停靠倒數，有人刷卡就延長停站，倒數結束自動開往下一站；到終點停住，按按鈕才讓全部乘客下車並開始新一趟。按鈕在自動模式下等於「立刻發車」。
- **統計預測停站**：依過去的起訖點（OD）統計，預測下一站大概有幾人上下車，每預測 1 人多停 2 秒（上限 20 秒）。OLED 顯示如 `NEXT C OFF2 ON1`。
- **到站預估**：依實際停站時間學習，站務頁顯示各站預估停靠時間。
- **擁擠度**：OLED 顯示 `LOAD 2/3 [##-]`；滿載時顯示 `BUS FULL`、紅綠燈同亮並換提示音（只提示，不拒絕上車）。
- **營運統計**：OD 熱力表、各站上下車人次、車資收入、尖峰載客、最近 5 趟摘要，可一鍵歸零（不影響餘額與交易）。
- **陌生卡自動開戶**：未登錄的卡第一次刷卡即自動開戶（一般票、餘額 0）並上車；站務頁也能手動註冊新卡並指定票種與初始餘額。
- **漏刷更正**：終點自動結算的行程可在站務頁改成實際下車站並退還差額，每趟一次。
- **異常與提醒**：陌生卡、餘額不足、負餘額、重複刷卡、終點自動結算等事件集中顯示，附「去儲值」「註冊這張卡」「更正下車站」捷徑。
- **低餘額提醒**：刷卡成功後餘額低於 30 元，OLED 額外顯示 `LOW BAL (<30)`。
- **熱點備援**：連不上手機熱點超過 30 秒，Pico 自己開 Wi-Fi 基地台（`BUS-R1`），站務頁照常可用。

## 系統架構

```text
 ┌──────────────── Raspberry Pi Pico 2 W（MicroPython, asyncio）────────────────┐
 │                                                                              │
 │  RC522 ──SPI──► drivers/rfid ──┐                    ┌──► drivers/display ──I2C──► SH1106 OLED
 │  按鈕  ──GPIO─► drivers/feedback┤                    ├──► drivers/feedback ──────► LED、蜂鳴器
 │                                ▼                    │                            │
 │                 core/（乘車狀態機、計費、自動行駛、預測、統計）                  │
 │                                ▲                    │                            │
 │                storage/repository（JSON 快照，Flash）  web/server（asyncio HTTP）  │
 │                                                     │                            │
 └─────────────────────────────────────────────────────┼────────────────────────────┘
                                                       │ Wi-Fi（手機熱點，或備援 AP）
                                     ┌─────────────────┴─────────────────┐
                               乘客頁 /（手機）                   站務頁 /admin（筆電）
```

- `core/`、`storage/`、`web/api.py` 是純邏輯，不 import `machine`、`network`、`framebuf`，因此能在電腦上完整測試；`tests/host/test_layering.py` 會檢查這項分層約定。
- 讀卡、按鈕、自動行駛與 HTTP Server 都是 asyncio 工作，同時運作、互不阻塞。
- RC522、SH1106 驅動與 HTTP Server 皆為自行撰寫，未使用第三方程式碼；網頁為原生 HTML／CSS／JavaScript，不依賴 CDN。

## 硬體

| 元件 | 用途 | 連接 |
| --- | --- | --- |
| Raspberry Pi Pico 2 W | 主控制器、Wi-Fi、網頁伺服器 | — |
| RC522 RFID 讀卡模組＋ MIFARE 卡 | 乘客刷卡 | SPI0（GP2–GP6） |
| SH1106 1.3 吋 OLED（128×64） | 車上資訊顯示 | I2C1（GP14、GP15） |
| 按鈕 | 推站／發車／終點清車 | GP16（內建上拉） |
| 綠色、紅色 LED（各串 330 Ω） | 成功／失敗燈號 | GP18、GP19 |
| 無源蜂鳴器模組 | 提示音 | GP20（PWM） |

所有模組都由 Pico 的 3V3(OUT) 供電。完整腳位對照與接線圖見 [docs/WIRING.md](docs/WIRING.md)。

![接線示意圖](docs/wiring.svg)

## 快速開始

### 需求

- Pico 2 W 專用 MicroPython 韌體 **v1.29.0**（`RPI_PICO2_W`）
- 電腦安裝 Python 3 與 [`mpremote`](https://docs.micropython.org/en/latest/reference/mpremote.html)（`pip install mpremote`）
- 一支可開熱點的手機（Pico 以 STA 模式連線）

### 部署

1. 將 MicroPython 韌體燒錄到 Pico 2 W。
2. 由範本建立 `firmware/secrets.py`，填入手機熱點的 SSID／密碼與站務管理密碼：
   ```bash
   cp firmware/secrets.example.py firmware/secrets.py
   ```
   `secrets.py` 已列在 `.gitignore`，不會進版控。
3. 把 `firmware/` 資料夾的**內容**複製到 Pico 根目錄：
   ```bash
   cd firmware
   mpremote fs cp -r config.py main.py secrets.py core storage drivers web lib :
   ```
4. 重新開機：`mpremote reset`。

只改了少數檔案時可逐一上傳，例如 `mpremote fs cp firmware/core/transaction.py :core/transaction.py`。
板子上已有 `secrets.py` 時不必重傳，以免覆蓋。

### 連線

開機後 OLED 待機畫面最後一行會顯示 IP。手機或筆電連上同一個熱點後開啟：

- 乘客頁：`http://<IP>/`
- 站務頁：`http://<IP>/admin`（需輸入管理密碼，不分大小寫；可用 `/admin#stats` 直接開統計分頁）

若 OLED 顯示 `AP 192.168.4.1`，代表已切換到熱點備援，請改連 Pico 開的 Wi-Fi（預設 `BUS-R1`，密碼為 `secrets.py` 中的 `AP_PASSWORD`）。

## 使用方式

### 車上

| 動作 | 結果 |
| --- | --- |
| 不在車上的乘客刷卡 | 上車：綠燈、成功音，OLED 顯示上車站與餘額 |
| 車上乘客在其他站刷卡 | 下車：扣除車資，OLED 顯示車資與剩餘餘額 |
| 同一站重複刷卡 | 不扣款、維持在車上：OLED 顯示 `ALREADY ON BUS`、紅燈、失敗音 |
| 餘額為負時刷卡上車 | 拒絕上車，需先儲值 |
| 滿載（3 人）後仍有人上車 | 照常上車，但顯示 `BUS FULL`、紅綠燈同亮 |
| 按按鈕（自動模式） | 立刻發車，開往下一站 |
| 按按鈕（手動模式） | 推進一站 |
| 在終點按按鈕 | 車上乘客全部以終點計費下車（標示為自動結算），回到 A 站開始新一趟 |

### 乘客頁 `/`

路線圖（目前站點、車上人數、下一站預估）、票價表，以及用卡號末 4 碼查詢餘額與最近交易；
終點自動結算的交易會加上 `auto` 標籤。

### 站務頁 `/admin`

分為三個分頁：

- **Live operations**：網頁推站、自動／手動切換、暫停、各站預估停靠時間、下一站上下車預測、異常與提醒。
- **Passengers & top-up**：全部帳戶、交易紀錄、模擬儲值、註冊新卡、漏刷更正。
- **Statistics**：OD 熱力表、各站上下車人次、車資收入、尖峰載客、最近 5 趟摘要、統計歸零。

## 票價與乘車規則

| 票種 | 首段（站差 1） | 每多 1 站 | A→B | A→E |
| --- | ---: | ---: | ---: | ---: |
| 一般票 | 15 | +5 | 15 | 30 |
| 學生票 | 12 | +4 | 12 | 24 |

金額單位為新臺幣元。學生票正好是一般票的 8 折，各站數皆為整數，不需取整。

- **餘額不足**：餘額不是負數就能上車；下車時照扣，餘額可扣成負數，之後儲值即可補回。餘額為負時拒絕上車。
- **終點站**：車輛停在終點，乘客可自行刷卡下車；按按鈕則讓車上乘客全部以終點計費下車，再開始新一趟。
- **交易保留**：最多保留最近 60 筆交易，超過時移除最舊的一筆並累計移除筆數。
- **儲值**：單筆上限 1000 元，餘額上限 10000 元；同一個 `request_id` 重送只會儲值一次。

## 設定

所有可調整的規則與數字都集中在 [`firmware/config.py`](firmware/config.py)，修改設定即可，不需改動核心程式。常用項目：

| 設定 | 預設值 | 說明 |
| --- | --- | --- |
| `STOP_IDS` | `["A", "B", "C", "D", "E"]` | 路線站點 |
| `FARE_TABLE` | 一般 15／+5、學生 12／+4 | 各票種費率 |
| `BUS_CAPACITY` | `3` | 車輛容量（擁擠度計算用） |
| `AUTO_MODE_DEFAULT` | `True` | 開機是否為自動行駛 |
| `AUTO_DWELL_MS`／`AUTO_EXTEND_MS`／`AUTO_MAX_DWELL_MS` | 8 秒／3 秒／20 秒 | 停站時間、每次刷卡延長、最長停站 |
| `AUTO_PREDICT_MS_PER_PERSON` | `2000` | 每預測 1 人多停的毫秒數，設 0 停用預測 |
| `ALLOW_NEGATIVE_BALANCE` | `True` | 是否允許扣成負餘額 |
| `LOW_BALANCE_WARN` | `30` | 低餘額提醒門檻 |
| `MAX_TRANSACTIONS` | `60` | 交易保留筆數 |
| `MAX_PASSENGERS` | `10` | 帳戶上限（含自動開戶） |
| `AUTO_ENROLL_UNKNOWN` | `True` | 陌生卡是否自動開戶 |
| `SEED_PASSENGERS` | 三張測試卡 | 初始帳戶 |
| `AP_FALLBACK_AFTER_MS` | `30000` | 熱點連不上多久後改開備援 AP |

裝置資料存在 `/data/state.json`（另有 `.bak` 備份）。快照優先於設定檔，因此修改 `SEED_PASSENGERS` 或 `STOP_IDS` 後，
需刪除板子上的 `/data/state.json*` 才會套用。

### 主要設計決策

| 項目 | 決定 | 理由 |
| --- | --- | --- |
| 資料保存 | 整份 JSON 快照，先寫暫存檔再替換，保留 `.bak` | 寫入失敗可回滾，斷電後能從備份恢復 |
| 交易上限 60 筆 | 實機壓測最壞情況（10 個帳戶）存檔最久 442 ms | 存檔期間 asyncio 會暫停，筆數越多刷卡越卡頓 |
| 負餘額 | 允許扣成負數，負數時不能上車 | 乘客不會因餘額不足而無法下車，欠款於儲值時補回 |
| 管理權限 | 封閉網路＋共用管理密碼（`X-Admin-Token` 標頭） | 教學原型的簡單防護；未設密碼則停用管理功能 |
| 交易時間 | 只顯示序號，不顯示時間 | 簡化顯示，以序號排序交易 |

## 專案結構

```text
firmware/                 # 內容即為部署到 Pico 根目錄的檔案
├── main.py               # 啟動、asyncio 事件迴圈、服務組裝
├── config.py             # 腳位、路線、票價、各項上限
├── secrets.example.py    # Wi-Fi 與管理密碼範本（複製成 secrets.py）
├── core/                 # 純邏輯，可在電腦上測試
│   ├── fare.py           # 計費
│   ├── passenger.py      # UID 正規化、帳戶
│   ├── station.py        # 路線與站點
│   ├── trip.py           # 乘客乘車狀態機
│   ├── transaction.py    # TicketingService：刷卡、推站、儲值、查詢、統計、開戶、更正
│   ├── autopilot.py      # 自動行駛：停站倒數、刷卡延長、預估停靠時間
│   ├── forecast.py       # 依 OD 統計預測各站上下車人數
│   ├── enroll.py         # 註冊新卡模式
│   └── monitor.py        # 異常與提醒
├── storage/repository.py # JSON 快照保存與恢復
├── drivers/              # 硬體驅動與包裝
│   ├── mfrc522.py        # RC522 SPI 驅動
│   ├── sh1106.py         # SH1106 OLED 驅動
│   ├── rfid.py           # 讀卡防重複觸發
│   ├── display.py        # OLED 畫面配置
│   ├── feedback.py       # LED、蜂鳴器、按鈕防彈跳
│   └── netpolicy.py      # 熱點備援切換規則
├── web/
│   ├── api.py            # API 路由與輸入驗證
│   ├── server.py         # asyncio HTTP Server
│   └── static/           # 乘客頁（index.html、rider.js）、站務頁（admin.html、admin.js）、共用 common.js、style.css
└── lib/THIRD_PARTY.md    # 第三方程式碼紀錄（目前未使用）
tests/
├── host/                 # 電腦端單元測試（CPython 與 MicroPython 皆可執行）
└── hardware/             # 實機測試腳本
tools/
├── gen_wiring_svg.py     # 產生 docs/wiring.svg
└── sim_dwell.py          # 停站策略模擬器
docs/
├── WIRING.md             # 腳位對照表與接線說明
├── wiring.svg            # 接線示意圖
└── sim_dwell.svg         # 停站策略模擬結果
TECHNICAL_SPEC.md         # 技術規格文件
```

## 測試

### 電腦端測試

共 178 個測試，涵蓋計費、乘車狀態機、儲值去重、快照回滾、API 驗證、自動行駛、預測與統計。
同一組測試在 CPython 與 MicroPython unix port 上都要通過，以避免只在 MicroPython 才出現的相容性問題。

```bash
pip install pytest
python3 -m pytest tests/host          # CPython
micropython tests/host/run_mp.py      # MicroPython unix port（不需 pytest）
```

### 實機測試

以下腳本皆用 `mpremote run <檔案>` 執行，執行時會中斷主程式，結束後 `mpremote reset` 即恢復。

| 腳本 | 用途 |
| --- | --- |
| `tests/hardware/i2c_scan.py` | 掃描 I2C，確認 OLED 位址 |
| `tests/hardware/oled_test.py` | 檢查 OLED 外框是否完整（調整 `OLED_COLUMN_OFFSET`） |
| `tests/hardware/read_uid.py` | 確認 RC522 版本並讀出卡片 UID |
| `tests/hardware/feedback_test.py` | 測試 LED、蜂鳴器與按鈕 |
| `tests/hardware/stress_transactions.py` | 交易紀錄滿載壓測（在獨立資料夾 `/data_stress` 執行，結束後自動刪除） |

### 驗證結果

RC522、OLED、LED、蜂鳴器、按鈕、Flash 存取與重開機恢復、Wi-Fi 與兩個網頁，以及自動行駛、擁擠度、營運統計、
陌生卡開戶、漏刷更正、低餘額提醒等功能，都已在 Pico 2 W 實機上驗證通過。
交易滿載壓測：60 筆、10 個帳戶時每次存檔最久 442 ms，快照 12.9 KB，剩餘 RAM 至少 335 KB，0 次失敗。

## 停站策略模擬器

`tools/sim_dwell.py` 直接使用韌體的 `core/autopilot.py` 與 `core/forecast.py`，在電腦上模擬多趟行駛，
比較「固定停 8 秒」「固定停 20 秒」「刷卡延長」「刷卡延長＋統計預測」四種策略的漏載、漏刷與停站時間（只需 Python 3 標準函式庫）：

```bash
python3 tools/sim_dwell.py --svg docs/sim_dwell.svg
```

乘客模型（各站上車人數、目的地、走到讀卡機的時間）是寫在檔案開頭的假設值，結果只用來比較策略間的相對差異。

![停站策略模擬結果](docs/sim_dwell.svg)

### 預測方法

車上每位乘客依上車站 b，計算「坐到 s 站的人當中在 s 站下車的比例」
`od[b][s] / (od[b][s] + od[b][s+1] + …)`，加總即為 s 站的預測下車人數；某個上車站還沒有資料時，假設剩下各站機率相同。
預測上車人數為該站累計上車人次除以完成趟數。預測只採用乘客自己刷卡下車的資料（`od`），不含終點自動結算（`od_auto`）。
預測只決定到站時的初始停站時間，實際有人刷卡時仍會延長。

## API 參考

需要權限的 API 必須帶 `X-Admin-Token` 標頭（管理密碼）。

| Method | Path | 權限 | 說明 |
| --- | --- | --- | --- |
| GET | `/` | 公開 | 乘客頁 |
| GET | `/admin` | 頁面公開，資料需密碼 | 站務頁 |
| GET | `/api/status` | 公開 | 路線、目前站點、趟次、車上人數、自動行駛狀態、下一站預測（`forecast_next`） |
| GET | `/api/fares` | 公開 | 站點與費率表 |
| GET | `/api/card?last4=XXXX` | 公開 | 以卡號末 4 碼查詢餘額、狀態與最近 10 筆交易 |
| GET | `/api/passengers` | 管理 | 帳戶、票種、餘額、乘車狀態（UID 只顯示末 4 碼） |
| GET | `/api/transactions?limit=20` | 管理 | 最近交易，最新在前，最多 50 筆 |
| POST | `/api/topup` | 管理 | 模擬儲值 |
| GET | `/api/stats` | 管理 | 營運統計：OD 矩陣（`od`、`od_auto`）、各站上下車人次、車資收入、趟數、尖峰載客 |
| POST | `/api/stats/reset` | 管理 | 營運統計歸零（餘額與交易不受影響） |
| POST | `/api/enroll` | 管理 | 開啟 30 秒註冊模式：`{"type", "balance"}`；加 `"use_last_unknown": true` 直接註冊 60 秒內刷過的陌生卡 |
| POST | `/api/enroll/cancel` | 管理 | 取消註冊模式 |
| GET | `/api/corrections` | 管理 | 最近 10 筆終點自動結算的行程，含可更正的下車站與退款金額 |
| POST | `/api/corrections` | 管理 | 漏刷更正：`{"trip_id", "stop_index"}`，退還差額（`REFUND` 交易），每趟一次 |
| POST | `/api/auto` | 管理 | 切換自動行駛：`{"mode": "auto"\|"manual"}` 或 `{"paused": true\|false}` |
| POST | `/api/station/advance` | 管理 | 網頁推站（等同按一次按鈕）；可帶 `{"expect_index", "expect_run"}` 防止重送多推一站，不符回 409 `STALE_STATE` |
| GET | `/api/alerts` | 管理 | 異常與提醒：各結果代碼次數、最近 20 筆提醒（只存 RAM） |
| POST | `/api/alerts/clear` | 管理 | 清除提醒 |

儲值請求範例：

```json
{"passenger_id": "P001", "amount": 100, "request_id": "demo-topup-001"}
```

同一個 `request_id` 以相同內容重送只會儲值一次，並回傳原結果（`"duplicate": true`）；內容不同則回傳 409 `REQUEST_ID_CONFLICT`。

交易類型（`amount` 一律代表餘額變動量）：

| 類型 | 說明 | 金額 |
| --- | --- | --- |
| `BOARD` | 上車 | 0 |
| `ALIGHT` | 下車（終點自動結算帶 `"auto": true`） | 0 |
| `FARE` | 扣款（終點自動結算帶 `"auto": true`） | 負數 |
| `TOPUP` | 儲值 | 正數 |
| `ENROLL` | 開戶 | 初始餘額 |
| `REFUND` | 漏刷更正退款 | 正數 |

## 已知限制

- 任意時間點斷電（寫入快照途中）尚未刻意測試；設計上靠暫存檔替換與 `.bak` 備份恢復。
- 統計預測停站已通過電腦端測試與模擬，但預測準確度尚未在實際行駛中量測。
- 熱點備援 AP 已驗證筆電可連線開啟站務頁，手機連線尚未驗證。
- 每次刷卡都會整份重寫快照，存檔期間其他工作會短暫暫停，因此交易只保留 60 筆。
- 管理密碼以明文 HTTP 傳送，只適合在封閉網路中展示使用。

## 團隊

Group 12，嵌入式系統期末專題。

| 成員 | 負責項目 |
| --- | --- |
| Member A | 系統設計與韌體 |
| Member B | 硬體、網頁與展示影片 |
| Member C | 創新功能與模擬 |

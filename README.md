# RFID 公車票證系統（Embedded Systems Final Project）

Group 12 期末專題：以 Raspberry Pi Pico 2 W + MicroPython 實作的模擬公車電子票證系統。
規格見 [`TECHNICAL_SPEC.md`](TECHNICAL_SPEC.md)（v0.1）。

> **目前狀態（2026-12-19）：功能已凍結，所有硬體模組與 12-15 新增功能都已實機驗證。**
> 展示日 2026-12-23。RC522、OLED、LED、蜂鳴器、按鈕、Flash、Wi-Fi 與 Dashboard 都已在 Pico 2 W 上測試通過；
> 12-15 加入的自動行駛、營運統計、新卡開戶、漏刷更正與熱點備援也已在板子上驗證。
> 12-19 加入的低餘額提醒與「終點自動扣款」標籤已通過電腦端測試，尚未上板實測（見「驗證狀態」）。
> 站點（Q2）與同站重複刷卡（Q7）已於 12-19 定案；尚未定案的只剩分工與少數細部參數（見「設定與決策」）。

## 功能總覽

**車上（Pico 2 W）**
- 刷卡上下車（A→E 五站，單向），依站差與票種計費；允許負餘額，餘額為負時拒絕上車。
- 同站重複刷卡：不扣款、維持在車上，OLED 顯示 `ALREADY ON BUS`，亮紅燈並發失敗提示音。
- 自動行駛（開機預設）：每站停靠倒數，有人刷卡就延長停站，倒數結束自動前進；到終點停住，按按鈕才全部下車並開新一趟。按鈕在自動模式下＝立刻發車。
- 統計預測停站：到站時依過去的起訖點統計，預測這一站大概幾人上下車，每預測 1 人多停 2 秒（上限一樣 20 秒）；OLED 顯示下一站預測，例如 `NEXT C OFF2 ON1`。
- 擁擠度：OLED 顯示 `LOAD 2/3 [##-]`，滿載時顯示 `BUS FULL`、紅綠燈同亮並換提示音，只提示不擋人。
- 陌生卡第一次刷卡自動開戶並上車（一般票、餘額 0）。
- 熱點備援：連不上手機熱點超過 30 秒時，Pico 自己開 Wi-Fi（`BUS-R1`）。
- 低餘額提醒：刷卡成功後餘額低於 30（`LOW_BALANCE_WARN`），OLED 在 `BAL` 下方多顯示 `LOW BAL (<30)`，只提醒不擋人。

**乘客頁 `/`（手機）**：路線圖、票價表、用卡號末 4 碼查餘額與最近交易；終點自動結算的交易標示「終點自動下車／終點自動扣款」。

**站務頁 `/admin`（需管理密碼）**
- 乘客與交易：全部帳戶、交易紀錄、模擬儲值、註冊新卡（30 秒內感應即開戶）。
- 車輛控制：網頁推站、自動／手動切換、暫停、各站預估停靠時間（依實際停站時間學習）、下一站上下車預測。
- 營運統計：起訖點（OD）熱力表、各站上下車人次、車資收入、尖峰載客、最近 5 趟摘要，可一鍵歸零（不影響餘額與交易）。
- 異常與提醒：陌生卡、餘額不足、負餘額、重複刷卡、終點自動結算等，附「去儲值」「註冊這張卡」「更正下車站」捷徑。
- 漏刷卡更正：終點自動結算的行程可改成實際下車站並退差額，每趟一次。
- 交易紀錄中終點自動結算的 ALIGHT／FARE 會標示「終點自動下車／終點自動扣款」。

## 目錄

```text
firmware/                 # 內容 = 部署到 Pico 根目錄的檔案
├── main.py               # 啟動、asyncio 事件迴圈、服務組裝
├── config.py             # 腳位、路線、票價、上限；暫定值都標 [暫定]
├── secrets.example.py    # Wi-Fi 與管理密碼範例（複製成 secrets.py，不進版控）
├── core/                 # 純邏輯，不 import machine/network，可在電腦測試
│   ├── fare.py           # 計費（F3）
│   ├── passenger.py      # UID 正規化、帳戶（F1）
│   ├── station.py        # 路線與站點（F2）
│   ├── trip.py           # 每位乘客的 FSM（F2）
│   ├── transaction.py    # TicketingService：刷卡、推站、儲值、查詢、統計、開戶、更正（F2–F4）
│   ├── autopilot.py      # 自動行駛：停站倒數、刷卡延長、預估停靠時間
│   ├── forecast.py       # 統計預測停站：用起訖點統計預測各站上下車人數
│   ├── enroll.py         # 註冊新卡模式（只存 RAM）
│   └── monitor.py        # 異常與提醒（只存 RAM）
├── storage/repository.py # JSON 快照保存與恢復（F4）
├── drivers/              # 硬體包裝（F1、F5）
│   ├── mfrc522.py        # RC522 SPI 驅動（自寫）
│   ├── sh1106.py         # SH1106 OLED 驅動（自寫）
│   ├── rfid.py           # 讀卡防重複觸發
│   ├── display.py        # OLED 畫面
│   ├── feedback.py       # LED、蜂鳴器、按鈕防彈跳
│   └── netpolicy.py      # 熱點備援切換規則
├── web/
│   ├── api.py            # API 路由（可在電腦測試）
│   ├── server.py         # asyncio HTTP Server
│   └── static/           # Dashboard（原生 HTML/CSS/JS，無 CDN）
│                         #   index.html / rider.js：乘客頁 /；admin.html / admin.js：站務頁 /admin
│                         #   common.js、style.css：兩頁共用
└── lib/THIRD_PARTY.md    # 第三方程式碼紀錄（目前沒有使用）
tests/
├── host/                 # 電腦端測試
└── hardware/             # 實機測試腳本（硬體驗證與壓力測試）
```

## 設定與決策

所有可調整的規則與數字都集中在 `firmware/config.py`，未定案的值以 `[暫定]` 標示，改設定即可，不需改核心程式。

### 已定案

| Q | 事項 | 決定 | 設定位置 |
| --- | --- | --- | --- |
| Q1 | 站點切換方式 | 12-15 改為開機預設「自動行駛」：停站倒數、成功刷卡延長停站、倒數結束自動推進，終點不自動清車；按鈕＝立刻發車。站務頁可切回手動（按一次推一站）、暫停或網頁推站 | `AUTO_MODE_DEFAULT`、`PIN_BUTTON` |
| Q2 | 站點 | A→E 五站，單向（2026-12-19） | `STOP_IDS` |
| Q3 | 票價 | 一般票與學生票各自獨立費率表；站差 1 收首段價，之後每站加價。一般票 15 / +5、學生票 12 / +4（學生票等於一般票 8 折，免取整）（2026-12-13） | `FARE_TABLE` |
| Q4 | 餘額不足 | 允許負餘額：餘額不是負數就能上車，下車照扣、可扣成負數；餘額為負時拒絕上車，需先儲值（2026-12-08） | `ALLOW_NEGATIVE_BALANCE`、`MIN_BOARDING_BALANCE` |
| Q6 | 終點站 | 停在終點，乘客可自己刷卡下車；終點再按按鈕＝全部下車：車上乘客一律以終點計費扣款（ALIGHT 與 FARE 交易都標 `auto`，乘客頁與站務頁顯示「終點自動下車／終點自動扣款」），再開新一趟（回第一站、`run_id`+1）（2026-12-13） | — |
| Q7 | 同站重複刷卡 | 維持上車狀態、不扣款，回傳 `ALREADY_BOARDED`；只提示（OLED `ALREADY ON BUS`、紅燈、失敗提示音），站務頁「異常與提醒」會記一筆重複刷卡（2026-12-19） | — |
| Q8 | 交易保留 | 最多 60 筆；超過時移除最舊並累計筆數，在 Dashboard 顯示提示。12-13 實機壓測 300 筆時每次存檔約 1.3 秒、100 筆約 0.36 秒，取 100；12-15 快照加入統計等欄位後，100 筆最壞情況存檔最久 0.68 秒，因此降為 60（站務頁本來就只顯示 50 筆）（2026-12-15） | `MAX_TRANSACTIONS` |
| Q9 | Wi-Fi | STA 模式連手機熱點（2026-12-13）；12-15 加熱點備援：連不上超過 30 秒且 `secrets.py` 有 `AP_PASSWORD` 時，Pico 自己開 AP（預設 `BUS-R1`，網址 `http://192.168.4.1/admin`），維持到重開機 | `secrets.py`、`AP_FALLBACK_AFTER_MS` |
| — | 車輛容量 | 3 人；滿載只提示（OLED、燈號、提示音），不拒絕上車（2026-12-15） | `BUS_CAPACITY` |
| — | 陌生卡 | 第一次刷卡自動開戶並上車，一般票、餘額 0；站務頁也可手動註冊並指定票種與初始餘額（2026-12-15） | `AUTO_ENROLL_UNKNOWN`、`AUTO_ENROLL_TYPE` |
| Q10 | 管理操作限制 | 封閉內網 + 共用管理密碼（`X-Admin-Token` 標頭，不分大小寫）；未設密碼則停用管理功能（2026-12-13） | `secrets.ADMIN_TOKEN` |
| Q11 | HTTP 實作 | 自寫 asyncio，不用第三方框架 | — |
| Q12 | 驅動 | RC522、SH1106 皆自寫（支援 4/7/10 位元組 UID） | — |
| Q13 | 韌體版本 | 全組統一 MicroPython v1.29.0（2026-08-24 build，`RPI_PICO2_W`）（2026-12-13） | — |
| Q14 | 電腦端測試 | CPython + pytest，並以 MicroPython unix port 執行同一組測試 | — |
| Q17 | 交易時間 | 不顯示時間，只顯示序號 | — |

### 仍為暫定

| Q | 事項 | 目前做法 | 設定位置 |
| --- | --- | --- | --- |
| Q5 | PENDING 解除 | 僅在 `ALLOW_NEGATIVE_BALANCE = False` 時使用（目前未啟用）：下車餘額不足轉 PENDING，下次刷卡或儲值後自動補扣 | `SETTLE_PENDING_ON_TOPUP` |
| — | 儲值上限 | 單筆 1000 元、餘額上限 10000 元；最近 100 個 `request_id` 保留去重結果 | `MAX_TOPUP_AMOUNT`、`MAX_BALANCE`、`MAX_REQUEST_IDS` |
| — | 測試卡 | 三張實體卡（2026-12-08 讀出）：P001 一般、P002 學生、P003 一般（初始餘額 20，用來測餘額不足） | `SEED_PASSENGERS` |
| — | 自動行駛參數 | 停站 8 秒、每次刷卡延長 3 秒、最長 20 秒 | `AUTO_DWELL_MS`、`AUTO_EXTEND_MS`、`AUTO_MAX_DWELL_MS` |
| — | 統計預測停站 | 每預測 1 人多停 2 秒；設 0 停用 | `AUTO_PREDICT_MS_PER_PERSON` |
| — | 低餘額提醒門檻 | 刷卡成功後餘額低於 30 元時 OLED 顯示 `LOW BAL (<30)`，只提醒不擋人（12-19 加入） | `LOW_BALANCE_WARN` |
| — | 帳戶上限 | 最多 10 個帳戶（含自動開戶） | `MAX_PASSENGERS` |
| — | 細部參數 | 蜂鳴器音型、LED 亮燈時間、輪詢間隔、OLED 偏移、HTTP 上限等 | `config.py` 中標 `[暫定]` 者 |
| — | 分工 | 待組員討論 | — |

## 驗證狀態

| 項目 | 狀態 |
| --- | --- |
| 計費、FSM、扣款、儲值、去重、交易上限（`core/`） | 電腦端測試通過（CPython + pytest；MicroPython unix port）；實機刷卡計費通過 |
| JSON 快照保存、備份回復、寫入失敗回滾（`storage/`） | 電腦端測試通過；實機 Flash 存取與重開機恢復通過。滿載壓測見 `tests/hardware/stress_transactions.py`；任意斷電（T12）仍未刻意測試 |
| API 路由、輸入驗證、管理密碼（`web/api.py`） | 電腦端測試通過；實機經手機熱點操作通過 |
| HTTP Server 與 Dashboard（乘客頁 `/`、站務頁 `/admin`） | 實機經手機熱點連線通過（2026-12-08） |
| RC522、SH1106 OLED、蜂鳴器、按鈕 | 實機通過（2026-12-08） |
| LED | 實機通過（2026-12-13） |
| 終點清車、票價、管理密碼不分大小寫 | 實機通過（2026-12-13） |
| 自動行駛、按鈕立刻發車、終點停住 | 實機通過（2026-12-15） |
| 擁擠度（`LOAD`、`BUS FULL`、燈號與提示音） | 實機通過（2026-12-15） |
| 營運統計、OD 熱力表、最近班次、統計歸零 | 實機通過（2026-12-15） |
| 陌生卡自動開戶、站務頁註冊新卡 | 實機通過（2026-12-15） |
| 漏刷卡更正退款、預估停靠時間 | 實機通過（2026-12-15） |
| 統計預測停站 | 電腦端測試通過；尚未實機驗證 |
| 低餘額提醒（`LOW BAL`）、終點自動扣款標籤 | 電腦端測試通過（2026-12-19）；尚未上板實測 |
| 熱點備援 AP | 電腦連 `BUS-R1` 可開站務頁（2026-12-15）；手機連線尚未驗證 |
| 新快照（含統計）存檔時間 | 實機壓測最壞情況（10 個帳戶）：100 筆時最久 675 ms；降為 60 筆後最久 442 ms、快照 12.9 KB、回收後剩餘 RAM 至少 335 KB、0 次失敗（2026-12-15） |

## 電腦端測試

```bash
pip install pytest
python3 -m pytest tests/host          # CPython
micropython tests/host/run_mp.py      # MicroPython unix port（不需 pytest）
```

目前共 178 個測試，CPython 環境全部通過（2026-12-19）；MicroPython unix port 上次完整執行是 12-15（當時 175 個全部通過）。

`core/`、`storage/`、`web/api.py` 不可 import `machine`、`network`、`framebuf`，
`tests/host/test_layering.py` 會檢查這項約定。

## 部署到 Pico 2 W

以下以 `mpremote` 為例（Windows 請在 PowerShell 中、專案資料夾內執行）：

1. 燒錄 Pico 2 W 專用 MicroPython 韌體 v1.29.0（`RPI_PICO2_W`）。
2. 從範本複製出 `firmware/secrets.py`（`secrets.example.py` → `secrets.py`），填入 Wi-Fi（手機熱點）與管理密碼。此檔已列在 `.gitignore`，不進版控。
3. 把 `firmware/` 的**內容**複製到 Pico 根目錄：
   ```bash
   cd firmware
   mpremote fs cp -r config.py main.py secrets.py core storage drivers web lib :
   ```
4. 重新開機（`mpremote reset`）。OLED 待機畫面最後一行會顯示 IP（若顯示 `AP 192.168.4.1`，表示已切到熱點備援，手機改連 `AP_SSID`），手機連同一個熱點後開 `http://<IP>/`（乘客頁）或 `http://<IP>/admin`（站務頁）。

只改了少數檔案時，逐一上傳即可，例如 `mpremote fs cp firmware/core/transaction.py :core/transaction.py`。
板子上已有 `secrets.py` 時不必重傳，避免覆蓋；要修改可先用 `mpremote fs cp :secrets.py firmware/secrets.py` 下載。

裝置上的資料存在 `/data/state.json`（另有 `.bak` 備份）。
修改 `SEED_PASSENGERS` 或 `STOP_IDS` 後，需刪除 `/data/state.json*` 才會套用（快照優先於設定檔）。

## 停站策略模擬器

`tools/sim_dwell.py` 直接使用韌體的 `core/autopilot.py` 與 `core/forecast.py`，在電腦上模擬多趟行駛，
比較「固定停 8 秒」「固定停 20 秒」「刷卡延長」「刷卡延長＋統計預測」四種策略的漏載、漏刷與停站時間（只需 Python 3 標準函式庫）：

```bash
python3 tools/sim_dwell.py --svg docs/sim_dwell.svg
```

乘客模型（各站上車人數、目的地、走到讀卡機的時間）是寫在檔案開頭的假設值，結果只用來比較策略間的相對差異。
目前結果見 [docs/sim_dwell.svg](docs/sim_dwell.svg)。

## 實機測試腳本

接線方式見 [docs/WIRING.md](docs/WIRING.md)（含示意圖與腳位對照表）。以下腳本皆用 `mpremote run <檔案>` 執行，執行時會中斷主程式，結束後 `mpremote reset` 即恢復。

| 腳本 | 用途 |
| --- | --- |
| `tests/hardware/i2c_scan.py` | 掃描 I2C，確認 OLED 位址 |
| `tests/hardware/oled_test.py` | 檢查 OLED 外框是否完整（調 `OLED_COLUMN_OFFSET`） |
| `tests/hardware/read_uid.py` | 確認 RC522 版本並讀出卡片 UID |
| `tests/hardware/feedback_test.py` | LED、蜂鳴器與按鈕 |
| `tests/hardware/stress_transactions.py` | 交易紀錄滿載壓測（在獨立資料夾 `/data_stress` 執行，結束後自動刪除，不動正式資料） |

若自寫的 RC522 或 SH1106 驅動不穩，可改用社群驅動，並記錄在 `firmware/lib/THIRD_PARTY.md`。

## API

| Method | Path | 權限 | 說明 |
| --- | --- | --- | --- |
| GET | `/` | 公開 | 乘客頁：路線圖、票價、用卡號末 4 碼查餘額 |
| GET | `/admin` | 頁面公開，資料需密碼 | 站務頁：全部乘客、交易紀錄、儲值、營運統計（OD 矩陣、擁擠度、最近班次）、異常與提醒 |
| GET | `/api/status` | 公開 | 路線、目前站點、趟次、車上人數、待結算人數、已移除交易筆數、下一站上下車預測（`forecast_next`） |
| GET | `/api/fares` | 公開 | 站點與費率表 |
| GET | `/api/card?last4=XXXX` | 公開 | 以卡號末 4 碼查詢該卡餘額、狀態與最近 10 筆交易 |
| GET | `/api/passengers` | `X-Admin-Token` | 帳戶、票種、餘額、乘車狀態（UID 只顯示末 4 碼） |
| GET | `/api/transactions?limit=20` | `X-Admin-Token` | 最近交易，最新在前，最多 50 筆 |
| POST | `/api/topup` | `X-Admin-Token` | 模擬儲值 |
| GET | `/api/stats` | `X-Admin-Token` | 營運統計：起訖點矩陣（`od` 自己刷卡下車、`od_auto` 終點自動結算）、各站上下車人次、車資收入、趟數、尖峰載客、容量 |
| POST | `/api/stats/reset` | `X-Admin-Token` | 營運統計歸零（餘額與交易紀錄不受影響） |
| POST | `/api/enroll` | `X-Admin-Token` | 註冊新卡：`{"type", "balance"}` 開啟 30 秒註冊模式（下一張感應的卡開戶）；加 `"use_last_unknown": true` 直接註冊 60 秒內刷過的陌生卡 |
| POST | `/api/enroll/cancel` | `X-Admin-Token` | 取消註冊模式 |
| GET | `/api/corrections` | `X-Admin-Token` | 最近 10 筆終點自動結算的行程，含可更正的下車站與退款金額 |
| POST | `/api/corrections` | `X-Admin-Token` | 漏刷更正：`{"trip_id", "stop_index"}`，改成實際下車站並退差額（`REFUND` 交易），每趟只能更正一次 |
| POST | `/api/auto` | `X-Admin-Token` | 自動行駛切換：`{"mode": "auto"\|"manual"}` 或 `{"paused": true\|false}`；目前狀態在 `/api/status` 的 `auto` 欄位 |
| POST | `/api/station/advance` | `X-Admin-Token` | 網頁推站，等同按一次實體按鈕（終點時＝終點清車）；可帶 `{"expect_index", "expect_run"}` 防止重送多推一站（不符回 409 `STALE_STATE`） |
| GET | `/api/alerts` | `X-Admin-Token` | 異常與提醒：各結果代碼次數、最近 20 筆規則式提醒（只存 RAM，重開機清空） |
| POST | `/api/alerts/clear` | `X-Admin-Token` | 清除提醒 |

陌生卡第一次刷卡會自動開戶並上車（`AUTO_ENROLL_UNKNOWN`，一般票、初始餘額 `AUTO_ENROLL_BALANCE` = 0），
開戶與上車在同一次存檔完成，失敗則整筆還原；終點站或帳戶數達 `MAX_PASSENGERS` 時不開戶。交易類型多兩種：`ENROLL`（金額＝初始餘額）、`REFUND`（漏刷更正退款，金額為正）。

營運統計存在快照的 `stats` 欄位，大小只和站數有關，不隨交易筆數成長；和交易在同一次存檔內更新，存檔失敗時一起回滾。
舊快照沒有 `stats` 時開機自動從 0 開始，不需要刪資料。擁擠度依 `BUS_CAPACITY`（目前 3）計算，只計已刷卡上車的人，
滿載時 OLED 顯示 `BUS FULL`、紅綠燈同亮並播放另一種提示音，但不拒絕上車。

儲值請求：

```json
{"passenger_id": "P001", "amount": 100, "request_id": "demo-topup-001"}
```

同一個 `request_id` 以相同內容重送，只會儲值一次並回傳原結果（`"duplicate": true`）；
內容不同則回傳 409 `REQUEST_ID_CONFLICT`。

交易類型：`BOARD`、`ALIGHT`（事件，金額 0；終點清車產生的會帶 `"auto": true`）、`FARE`（扣款，金額為負）、`TOPUP`（儲值，金額為正）、`ENROLL`（開戶，金額＝初始餘額）、`REFUND`（漏刷更正退款，金額為正）。
`amount` 一律代表餘額變動量。

統計預測停站（`core/forecast.py`）：車上每位乘客依上車站 b 計算「坐到 s 站的人當中在 s 站下車的比例」
`od[b][s] / (od[b][s] + od[b][s+1] + …)`，加總就是 s 站的預測下車人數；某個上車站還沒有資料時，假設剩下的站機率相同。
預測上車人數＝該站累計上車人次 ÷ 完成趟數。只用乘客自己刷卡下車的 `od`，不用終點自動結算的 `od_auto`。
預測只決定到站時一開始給多少停站時間，實際有人刷卡時照樣延長；統計歸零後回到平均估計。

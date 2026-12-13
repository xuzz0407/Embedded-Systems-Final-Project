# RFID 公車票證系統（Embedded Systems Final Project）

Group 12 期末專題：以 Raspberry Pi Pico 2 W + MicroPython 實作的模擬公車電子票證系統。
規格見 [`TECHNICAL_SPEC.md`](TECHNICAL_SPEC.md)（v0.1）。

> **目前狀態：初版程式，硬體尚未到貨。**
> 核心邏輯已在電腦端以 CPython 與 MicroPython unix port 測試；
> 所有硬體驅動（RC522、SH1106、LED、蜂鳴器、按鈕）、Wi-Fi 與 Pico 上的 Flash 寫入**都還沒有實機測試**。
> 詳見下方「驗證狀態」。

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
│   └── transaction.py    # TicketingService：刷卡、推站、儲值、查詢（F2–F4）
├── storage/repository.py # JSON 快照保存與恢復（F4）
├── drivers/              # 硬體包裝（F1、F5）
│   ├── mfrc522.py        # RC522 SPI 驅動（自寫）
│   ├── sh1106.py         # SH1106 OLED 驅動（自寫）
│   ├── rfid.py           # 讀卡防重複觸發
│   ├── display.py        # OLED 畫面
│   └── feedback.py       # LED、蜂鳴器、按鈕防彈跳
├── web/
│   ├── api.py            # API 路由（可在電腦測試）
│   ├── server.py         # asyncio HTTP Server
│   └── static/           # Dashboard（原生 HTML/CSS/JS，無 CDN）
└── lib/THIRD_PARTY.md    # 第三方程式碼紀錄（目前沒有使用）
tests/
├── host/                 # 電腦端測試
└── hardware/             # 實機測試腳本（P0 驗證用）
```

## 暫定決策（待組員確認）

規格中未定案的事項，本版先採用「規格分析與開發規劃」文件第 3.3 節的建議值，
**全部集中在 `firmware/config.py`，並以 `[暫定]` 標示**。確認後改設定即可，不需改核心程式。

| Q | 事項 | 本版暫定做法 | 設定位置 |
| --- | --- | --- | --- |
| Q1 | 站點切換方式 | 實體按鈕（GP16）推進；網頁推站屬擴充，未實作 | `PIN_BUTTON` |
| Q2 | 站點 | A→E 五站，單向 | `STOP_IDS` |
| Q3 | 票價 | 一般票與學生票各自獨立費率表。站差 1 收首段價，之後每站加價。一般票 15 / +5、學生票 12 / +4（**已定案**，2026-12-13；學生票等於一般票 8 折，免取整） | `FARE_TABLE` |
| Q4 | 餘額不足 | 允許負餘額：餘額不是負數就能上車，下車照扣、可扣成負數；餘額為負時拒絕上車，需先儲值 | `ALLOW_NEGATIVE_BALANCE`、`MIN_BOARDING_BALANCE` |
| Q5 | PENDING 解除 | 僅在 `ALLOW_NEGATIVE_BALANCE = False` 時使用：下車餘額不足轉 PENDING，下次刷卡或儲值後自動補扣；未結清前不可上車 | `SETTLE_PENDING_ON_TOPUP` |
| Q6 | 終點站 | 停在終點，乘客可自己刷卡下車；終點再按按鈕＝全部下車：車上乘客一律以終點計費扣款（ALIGHT 交易標 `auto`），再開新一趟（回第一站、`run_id`+1）（**已定案**，2026-12-13） | — |
| Q7 | 同站重複刷卡 | 維持上車狀態、不扣款，回傳 `ALREADY_BOARDED` | — |
| Q8 | 交易保留 | 最多 100 筆（**已定案**，2026-12-13；實機壓測 300 筆時每次存檔約 1.3 秒，100 筆約 0.36 秒）；超過時移除最舊並累計筆數，在 Dashboard 顯示提示；最近 100 個 `request_id` 保留去重結果 | `MAX_TRANSACTIONS`、`MAX_REQUEST_IDS` |
| Q9 | Wi-Fi | STA 模式連手機熱點（**已定案**，2026-12-13） | `secrets.py` |
| Q10 | 管理操作限制 | 封閉內網 + 共用管理密碼（`X-Admin-Token` 標頭，不分大小寫）；未設密碼則停用儲值（**已定案**，2026-12-13） | `secrets.ADMIN_TOKEN` |
| Q11 | HTTP 實作 | 自寫 asyncio，不用第三方框架 | — |
| Q12 | 驅動 | RC522、SH1106 皆自寫（支援 4/7/10 位元組 UID） | — |
| Q13 | 韌體版本 | MicroPython v1.29.0（2026-08-24 build，`RPI_PICO2_W`，Raspberry Pi Pico 2 W with RP2350）；全組統一使用此版（**已定案**，2026-12-13） | — |
| Q14 | 電腦端測試 | CPython + pytest，另可用 MicroPython unix port 執行同一組測試 | — |
| Q17 | 交易時間 | 不顯示時間，只顯示序號 | — |
| — | 儲值上限 | 單筆 1000 元、餘額上限 10000 元 | `MAX_TOPUP_AMOUNT`、`MAX_BALANCE` |
| — | 測試卡 UID | **佔位值**，卡片到貨後用 `tests/hardware/read_uid.py` 讀出再替換 | `SEED_PASSENGERS` |

## 驗證狀態

| 項目 | 狀態 |
| --- | --- |
| 計費、FSM、扣款、儲值、去重、交易上限（`core/`） | 電腦端測試通過（CPython 3.13 + pytest；MicroPython 1.22 unix port） |
| JSON 快照保存、備份回復、寫入失敗回滾（`storage/`） | 電腦端以模擬檔案系統錯誤測試通過；**Pico 上 LittleFS 的斷電行為未測**（T12、T13 需實機） |
| API 路由、輸入驗證、管理密碼（`web/api.py`） | 電腦端測試通過 |
| HTTP Server（`web/server.py`） | 在 MicroPython unix port 上跑過：查詢、儲值、重送去重、請求過大 413、讀取逾時 408、超過連線數 503；**Pico 2 W 上未測** |
| Dashboard 前端 | 以桌面瀏覽器連 unix port 伺服器測過，含手機寬度 |
| `main.py` 整體組裝 | 以假的 `machine` 模組在 unix port 上跑過開機、刷卡、按鈕推站；**實機未測** |
| RC522 驅動、SH1106 驅動、LED、蜂鳴器、按鈕、Wi-Fi | **完全未實機測試**，硬體到貨後依下方步驟驗證 |

## 電腦端測試

```bash
pip install pytest
python3 -m pytest tests/host          # CPython
micropython tests/host/run_mp.py      # MicroPython unix port（不需 pytest）
```

`core/`、`storage/`、`web/api.py` 不可 import `machine`、`network`、`framebuf`，
`tests/host/test_layering.py` 會檢查這項約定。

## 部署到 Pico 2 W

部署工具尚未定案，以下以 `mpremote` 為例：

1. 燒錄 Pico 2 W 專用 MicroPython 韌體（`RPI_PICO2_W`），全組統一版本並記錄在本檔（Q13）。
2. `cp firmware/secrets.example.py firmware/secrets.py`，填入 Wi-Fi 與管理密碼。
3. 把 `firmware/` 的**內容**複製到 Pico 根目錄：
   ```bash
   cd firmware
   mpremote fs cp -r config.py main.py secrets.py core storage drivers web lib :
   ```
4. 重新開機。OLED 待機畫面最後一行會顯示 IP，用瀏覽器開 `http://<IP>/`。

裝置上的資料存在 `/data/state.json`（另有 `.bak` 備份）。
修改 `SEED_PASSENGERS` 或 `STOP_IDS` 後，需刪除 `/data/state.json*` 才會套用（快照優先於設定檔）。

## 硬體到貨後的驗證順序（P0）

接線方式見 [docs/WIRING.md](docs/WIRING.md)（含示意圖與腳位對照表）。

1. `mpremote run tests/hardware/i2c_scan.py`：確認 OLED 位址，必要時改 `OLED_I2C_ADDR`。
2. 上傳 `firmware/` 後執行 `tests/hardware/oled_test.py`：檢查外框是否完整，必要時改 `OLED_COLUMN_OFFSET`。
3. `tests/hardware/read_uid.py`：確認 RC522 版本、讀卡距離、UID 長度與「持續貼卡只觸發一次」；把 UID 填入 `SEED_PASSENGERS`。
4. `tests/hardware/feedback_test.py`：確認 LED、蜂鳴器極性與按鈕。

若自寫的 RC522 或 SH1106 驅動不穩，可改用社群驅動，並記錄在 `firmware/lib/THIRD_PARTY.md`。

## API

| Method | Path | 說明 |
| --- | --- | --- |
| GET | `/` | Dashboard |
| GET | `/api/status` | 路線、目前站點、趟次、車上人數、待結算人數、已移除交易筆數 |
| GET | `/api/passengers` | 帳戶、票種、餘額、乘車狀態（UID 只顯示末 4 碼） |
| GET | `/api/transactions?limit=20` | 最近交易，最新在前，最多 50 筆 |
| POST | `/api/topup` | 模擬儲值，需 `X-Admin-Token` 標頭 |

儲值請求：

```json
{"passenger_id": "P001", "amount": 100, "request_id": "demo-topup-001"}
```

同一個 `request_id` 以相同內容重送，只會儲值一次並回傳原結果（`"duplicate": true`）；
內容不同則回傳 409 `REQUEST_ID_CONFLICT`。

交易類型：`BOARD`、`ALIGHT`（事件，金額 0）、`FARE`（扣款，金額為負）、`TOPUP`（儲值，金額為正）。
`amount` 一律代表餘額變動量。

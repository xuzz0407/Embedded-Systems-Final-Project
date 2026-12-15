# Wi-Fi 與管理密碼設定範例。
#
# 使用方式：複製成 secrets.py（同一層目錄）再填入實際值，然後上傳到 Pico。
# secrets.py 已列在 .gitignore，請勿提交到 git。

WIFI_SSID = ""        # 手機熱點或區域網路名稱；留空則不啟用 Wi-Fi，本地刷卡照常運作
WIFI_PASSWORD = ""

# Dashboard 儲值使用的共用管理密碼（暫定的存取限制方式，Q10）。
# 留空則停用 /api/topup。
ADMIN_TOKEN = ""

# 熱點備援（2026-12-15 新增）：連不上手機熱點超過 AP_FALLBACK_AFTER_MS（config.py）時，
# Pico 自己開一個 Wi-Fi，用手機連上後開 http://192.168.4.1/admin。
# AP_PASSWORD 至少 8 個字元；留空則不啟用備援。WIFI_SSID 留空但有設 AP_PASSWORD 時，開機直接開 AP。
AP_SSID = "BUS-R1"
AP_PASSWORD = ""

# Wi-Fi 與管理密碼設定範例。
#
# 使用方式：複製成 secrets.py（同一層目錄）再填入實際值，然後上傳到 Pico。
# secrets.py 已列在 .gitignore，請勿提交到 git。

WIFI_SSID = ""        # 手機熱點或區域網路名稱；留空則不啟用 Wi-Fi，本地刷卡照常運作
WIFI_PASSWORD = ""

# Dashboard 儲值使用的共用管理密碼（暫定的存取限制方式，Q10）。
# 留空則停用 /api/topup。
ADMIN_TOKEN = ""

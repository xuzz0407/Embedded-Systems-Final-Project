# OLED 畫面包裝（F5）。
#
# 畫面文字由純函式 idle_lines() / result_lines() 產生，可在電腦端測試；
# Display 只在內容改變時重繪，結果畫面顯示 result_ms 後自動回到待機畫面，
# 由主迴圈定期呼叫 tick()，不使用 sleep，不阻塞讀卡。
#
# 128×64 使用 framebuf 內建 8×8 字型：每行最多 16 字元、最多 8 行，只用 ASCII。

try:
    from time import ticks_diff
except ImportError:  # CPython 測試環境
    def ticks_diff(a, b):
        return a - b

MAX_COLS = 16

# 核心結果代碼 → 畫面第一行短訊息
_TITLES = {
    "BOARDED": "BOARD OK",
    "ALIGHTED": "ALIGHT OK",
    "PENDING_SETTLED": "PAID (PENDING)",
    "UNKNOWN_CARD": "UNKNOWN CARD",
    "INVALID_UID": "READ ERROR",
    "ALREADY_BOARDED": "ALREADY ON BUS",
    "NO_FURTHER_STOPS": "LAST STOP",
    "LOW_BALANCE": "LOW BALANCE",
    "INSUFFICIENT_BALANCE": "NOT ENOUGH $",
    "PENDING_UNPAID": "UNPAID FARE",
    "INVALID_TRIP": "INVALID TRIP",
    "TRIP_RUN_MISMATCH": "TRIP ERROR",
    "SAVE_FAILED": "SAVE FAILED",
    "ADVANCED": "NEXT STOP",
    "NEW_RUN": "NEW RUN",
    "RUN_HAS_PASSENGERS": "PAX ON BOARD",
}


def _fit(s):
    s = str(s)
    return s[:MAX_COLS]


def idle_lines(status, wifi_ip=None):
    stops = status["stops"]
    lines = [
        "BUS " + status["route_id"] + "  RUN " + str(status["run_id"]),
        "",
        "STOP: " + status["current_stop"],
        "(%d/%d)%s" % (status["current_stop_index"] + 1, len(stops),
                       " END" if status["is_terminal"] else ""),
        "ON BUS: %d" % status["on_board_count"],
    ]
    if status.get("pending_count"):
        lines.append("PENDING: %d" % status["pending_count"])
    lines.append("")
    lines.append(wifi_ip if wifi_ip else "WIFI: --")
    return [_fit(x) for x in lines[:8]]


def result_lines(result):
    code = result.get("code", "")
    lines = [_TITLES.get(code, code)]
    if result.get("passenger_id"):
        t = result.get("passenger_type")
        # 乘客頁查詢需要「卡片編號 + 卡號末 4 碼」，刷卡時兩者都顯示。
        tail = result.get("uid_last4")
        lines.append("CARD " + result["passenger_id"] + (" " + tail if tail else ""))
    if result.get("stop"):
        lines.append("STOP: " + str(result["stop"]))
    if result.get("fare") is not None:
        lines.append("FARE: %d" % result["fare"])
    if result.get("balance") is not None:
        lines.append("BAL: %d" % result["balance"])
    if code == "RUN_HAS_PASSENGERS":
        lines.append("ON BUS: %d" % result.get("on_board", 0))
    return [_fit(x) for x in lines[:8]]


class Display:
    def __init__(self, device, result_ms=3000):
        """device：具 fill/text/show 方法的 framebuf 物件（drivers.sh1106.SH1106）。"""
        self.device = device
        self.result_ms = result_ms
        self.result = None
        self.result_at = 0
        self._last_lines = None

    def _draw(self, lines):
        if lines == self._last_lines:
            return
        d = self.device
        d.fill(0)
        for i in range(len(lines)):
            d.text(lines[i], 0, i * 8, 1)
        d.show()
        self._last_lines = lines

    def show_result(self, result, now_ms):
        self.result = result
        self.result_at = now_ms
        self._draw(result_lines(result))

    def tick(self, now_ms, status, wifi_ip=None):
        if self.result is not None and ticks_diff(now_ms, self.result_at) < self.result_ms:
            return
        self.result = None
        self._draw(idle_lines(status, wifi_ip))

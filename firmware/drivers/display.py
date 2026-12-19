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
    "ENROLLED": "CARD ENROLLED",
    "ENROLL_DUPLICATE": "ALREADY ENROLLED",
    "PASSENGER_LIMIT": "CARD LIMIT",
}

LOAD_BAR_MAX = 5  # 載客長條最多幾格（16 字元限制）


def load_line(on_board, capacity):
    """擁擠度一行，例如 'LOAD 2/3 [##-]'；滿載時 'LOAD 3/3 FULL'；capacity <= 0 時回傳舊格式。"""
    if not capacity or capacity <= 0:
        return "ON BUS: %d" % on_board
    head = "LOAD %d/%d " % (on_board, capacity)
    if on_board >= capacity:
        return head + "FULL"
    width = min(capacity, LOAD_BAR_MAX, MAX_COLS - len(head) - 2)
    if width <= 0:
        return head.strip()
    filled = (on_board * width + capacity - 1) // capacity  # 有人就至少一格
    return head + "[" + "#" * filled + "-" * (width - filled) + "]"


def _fit(s):
    s = str(s)
    return s[:MAX_COLS]


def idle_lines(status, wifi_ip=None, auto_line=None, forecast_line=None):
    stops = status["stops"]
    lines = [
        "BUS " + status["route_id"] + "  RUN " + str(status["run_id"]),
        auto_line or "",
        "STOP: " + status["current_stop"],
        "(%d/%d)%s" % (status["current_stop_index"] + 1, len(stops),
                       " END" if status["is_terminal"] else ""),
        load_line(status["on_board_count"], status.get("capacity", 0)),
    ]
    if status.get("pending_count"):
        lines.append("PENDING: %d" % status["pending_count"])
    lines.append(forecast_line or "")
    lines.append(wifi_ip if wifi_ip else "WIFI: --")
    return [_fit(x) for x in lines[:8]]


# 低餘額提醒只用在這些「刷卡成功、乘客會看螢幕」的結果。
_LOW_BAL_CODES = ("BOARDED", "ALIGHTED", "PENDING_SETTLED")


def low_balance_line(result, threshold):
    """刷卡成功且餘額低於 threshold 時回傳 'LOW BAL (<30)'，否則回傳 None。"""
    if not threshold or threshold <= 0:
        return None
    if not result.get("ok") or result.get("code") not in _LOW_BAL_CODES:
        return None
    bal = result.get("balance")
    if bal is None or bal >= threshold:
        return None
    return "LOW BAL (<%d)" % threshold


def result_lines(result, low_balance=0):
    code = result.get("code", "")
    lines = [_TITLES.get(code, code)]
    if result.get("passenger_id"):
        t = result.get("passenger_type")
        # 乘客頁用卡號末 4 碼查詢，刷卡時顯示出來。
        tail = result.get("uid_last4")
        lines.append("CARD " + (tail or result["passenger_id"]))
    if result.get("stop"):
        lines.append("STOP: " + str(result["stop"]))
    if result.get("fare") is not None:
        lines.append("FARE: %d" % result["fare"])
    if result.get("balance") is not None:
        lines.append("BAL: %d" % result["balance"])
        low = low_balance_line(result, low_balance)
        if low:
            lines.append(low)
    if result.get("enrolled"):
        lines.append("NEW CARD")
    if result.get("full"):
        lines.append("BUS FULL %d/%d" % (result["load"], result["capacity"]))
    if code == "NEW_RUN" and result.get("auto_alighted"):
        lines.append("AUTO ALIGHT: %d" % result["auto_alighted"])
    return [_fit(x) for x in lines[:8]]


class Display:
    def __init__(self, device, result_ms=3000, low_balance=0):
        """device：具 fill/text/show 方法的 framebuf 物件（drivers.sh1106.SH1106）。
        low_balance：低餘額提醒門檻（config.LOW_BALANCE_WARN），0 表示不提醒。"""
        self.device = device
        self.result_ms = result_ms
        self.low_balance = low_balance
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
        self._draw(result_lines(result, self.low_balance))

    def tick(self, now_ms, status, wifi_ip=None, auto_line=None, forecast_line=None):
        if self.result is not None and ticks_diff(now_ms, self.result_at) < self.result_ms:
            return
        self.result = None
        self._draw(idle_lines(status, wifi_ip, auto_line, forecast_line))

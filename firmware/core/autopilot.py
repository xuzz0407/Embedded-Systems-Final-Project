# 自動行駛模式（候選 I11：自適應停站）。
#
# 手動模式（預設）：和原本一樣，按一次按鈕推進一站。
# 自動模式：到站後開始停站倒數，倒數結束就自動推進到下一站；
#   停站期間每有一筆成功刷卡（上車／下車）就延長停站時間，但總停站時間有上限。
#   這就是「依上下車人數自適應」：沒人刷卡的站很快發車，人多的站停比較久。
# 不變的規則：
#   - 推站一律呼叫 TicketingService.advance_stop()，與實體按鈕相同。
#   - 終點站不會自動清車（清車會扣款），一定要按按鈕或在站務頁確認。
#   - 自動模式下按按鈕＝立刻發車。
# 狀態只放 RAM；重開機回到 config 設定的預設模式。純邏輯，可在電腦端測試。

try:
    from time import ticks_diff, ticks_add
except ImportError:  # CPython 測試環境
    def ticks_diff(a, b):
        return a - b

    def ticks_add(a, b):
        return a + b

MANUAL = "manual"
AUTO = "auto"

# 會延長停站時間的刷卡結果（乘客真的上下車）
_EXTEND_CODES = ("BOARDED", "ALIGHTED", "PENDING_SETTLED")


class AutoPilot:
    def __init__(self, dwell_ms=8000, extend_ms=3000, max_dwell_ms=20000, retry_ms=2000, enabled=False):
        self.dwell_ms = dwell_ms
        self.extend_ms = extend_ms
        self.max_dwell_ms = max_dwell_ms
        self.retry_ms = retry_ms
        self.enabled = enabled
        self.paused = False
        self._key = None        # (run_id, stop_index)：偵測站點是否改變
        self._arrived = 0       # 到站時間
        self._deadline = 0      # 預定發車時間
        self.extensions = 0     # 本站延長次數
        self.terminal = False

    # ------------------------------------------------------------------
    def _restart(self, now_ms):
        self._arrived = now_ms
        self._deadline = ticks_add(now_ms, self.dwell_ms)
        self.extensions = 0

    def set_mode(self, mode, now_ms):
        if mode not in (AUTO, MANUAL):
            raise ValueError("mode")
        self.enabled = mode == AUTO
        self.paused = False
        self._key = None        # 下一次 tick 重新開始倒數
        return self.view(now_ms)

    def set_paused(self, paused, now_ms):
        self.paused = bool(paused)
        if not self.paused:
            self._key = None    # 繼續時重新倒數，避免一恢復就立刻發車
        return self.view(now_ms)

    def tick(self, now_ms, status):
        """主迴圈定期呼叫；需要推站時回傳 True（由呼叫端執行 advance_stop）。"""
        key = (status["run_id"], status["current_stop_index"])
        self.terminal = bool(status["is_terminal"])
        if key != self._key:
            self._key = key
            self._restart(now_ms)
        if not self.enabled or self.paused or self.terminal:
            return False
        if ticks_diff(now_ms, self._deadline) >= 0:
            # 先把下次嘗試延後；推站成功時站點改變，會重新開始倒數。
            self._deadline = ticks_add(now_ms, self.retry_ms)
            return True
        return False

    def on_result(self, result, now_ms):
        """刷卡成功時延長停站，總停站時間不超過 max_dwell_ms。"""
        if not self.enabled or self.paused or self.terminal or self._key is None:
            return
        if not result.get("ok") or result.get("code") not in _EXTEND_CODES:
            return
        limit = ticks_add(self._arrived, self.max_dwell_ms)
        new = ticks_add(self._deadline, self.extend_ms)
        if ticks_diff(new, limit) > 0:
            new = limit
        if ticks_diff(new, self._deadline) > 0:
            self._deadline = new
            self.extensions += 1

    def remaining_ms(self, now_ms):
        r = ticks_diff(self._deadline, now_ms)
        return r if r > 0 else 0

    def view(self, now_ms):
        if not self.enabled:
            phase = "manual"
        elif self.paused:
            phase = "paused"
        elif self.terminal:
            phase = "terminal"
        else:
            phase = "dwell"
        return {
            "mode": AUTO if self.enabled else MANUAL,
            "paused": self.paused,
            "phase": phase,
            "remaining_ms": self.remaining_ms(now_ms) if phase == "dwell" else None,
            "extensions": self.extensions,
            "dwell_ms": self.dwell_ms,
            "extend_ms": self.extend_ms,
            "max_dwell_ms": self.max_dwell_ms,
        }

    def oled_line(self, now_ms):
        """OLED 一行（16 字元內）；手動模式回傳 None。"""
        if not self.enabled:
            return None
        if self.paused:
            return "AUTO PAUSED"
        if self.terminal:
            return "END: PRESS BTN"
        s = (self.remaining_ms(now_ms) + 999) // 1000
        line = "AUTO DEP %ds" % s
        if self.extensions:
            line += " +%d" % self.extensions
        return line

# 異常交易偵測（候選 I05）：依刷卡與推站結果，以固定規則產生站務提醒。
#
# 只存在 RAM：不寫 Flash，不拖慢刷卡；重開機後清空。
# 提醒最多保留 max_alerts 筆（環形），計數器只按結果代碼累計，大小有上限。
# 規則式判斷，不是機器學習。
#
# 時間用 time.ticks_ms()，只用來顯示「幾秒前」與判斷連續事件，不代表真實時刻。

try:
    from time import ticks_diff
except ImportError:  # CPython 測試環境
    def ticks_diff(a, b):
        return a - b

INFO = "info"
WARN = "warn"
ERROR = "error"

# 失敗結果中屬於系統問題的代碼
_SYSTEM_ERRORS = ("SAVE_FAILED", "TRIP_RUN_MISMATCH", "INVALID_TRIP")


class Monitor:
    def __init__(self, max_alerts=20, repeat_n=3, repeat_window_ms=30000):
        self.max_alerts = max_alerts
        self.repeat_n = repeat_n
        self.repeat_window_ms = repeat_window_ms
        self.clear()

    def clear(self):
        self.counts = {}
        self.alerts = []
        self.next_id = 1
        self._unknown = None   # [uid_last4, 次數, 第一次時間]
        self._read_err = None  # [次數, 第一次時間]

    # ------------------------------------------------------------------
    def _add(self, now_ms, level, kind, **fields):
        a = {"id": self.next_id, "t_ms": now_ms, "level": level, "kind": kind}
        for k in fields:
            a[k] = fields[k]
        self.next_id += 1
        self.alerts.append(a)
        while len(self.alerts) > self.max_alerts:
            self.alerts.pop(0)
        return a

    def _within(self, now_ms, since_ms):
        return ticks_diff(now_ms, since_ms) <= self.repeat_window_ms

    def record(self, result, now_ms):
        """記錄一個 TicketingService 結果；回傳這次新增的提醒清單。"""
        code = result.get("code", "")
        if not result.get("ok", False):
            self.counts[code] = self.counts.get(code, 0) + 1
        before = self.next_id
        pid = result.get("passenger_id")
        stop = result.get("stop")

        if code == "UNKNOWN_CARD":
            tail = result.get("uid_last4")
            u = self._unknown
            if u is not None and u[0] == tail and self._within(now_ms, u[2]):
                u[1] += 1
            else:
                u = self._unknown = [tail, 1, now_ms]
            if u[1] == self.repeat_n:
                self._add(now_ms, WARN, "UNKNOWN_REPEAT", uid_last4=tail, count=u[1], stop=stop)
            elif u[1] == 1:
                self._add(now_ms, INFO, "UNKNOWN_CARD", uid_last4=tail, stop=stop, reason=result.get("reason"))
        elif code == "INVALID_UID":
            r = self._read_err
            if r is not None and self._within(now_ms, r[1]):
                r[0] += 1
            else:
                r = self._read_err = [1, now_ms]
            if r[0] == self.repeat_n:
                self._add(now_ms, WARN, "READ_UNSTABLE", count=r[0])
        elif code == "LOW_BALANCE":
            self._add(now_ms, WARN, "BLOCKED_LOW_BALANCE", passenger_id=pid,
                      balance=result.get("balance"), stop=stop)
        elif code == "ALREADY_BOARDED":
            self._add(now_ms, INFO, "REPEAT_TAP", passenger_id=pid, stop=stop)
        elif code in ("ALIGHTED", "PENDING_SETTLED"):
            bal = result.get("balance")
            if bal is not None and bal < 0:
                self._add(now_ms, WARN, "NEGATIVE_BALANCE", passenger_id=pid, balance=bal,
                          fare=result.get("fare"), stop=stop)
        elif code == "NEW_RUN":
            for a in result.get("auto_alight") or []:
                level = WARN if a["balance"] < 0 else INFO
                self._add(now_ms, level, "AUTO_ALIGHT", passenger_id=a["passenger_id"],
                          fare=a["fare"], balance=a["balance"], stop=result.get("terminal_stop"))
        elif code == "BOARDED" and result.get("enrolled"):
            self._add(now_ms, INFO, "AUTO_ENROLLED", passenger_id=pid, uid_last4=result.get("uid_last4"),
                      passenger_type=result.get("passenger_type"), balance=result.get("balance"),
                      last4_conflict=result.get("last4_conflict", False), stop=stop)
        elif code == "ENROLLED":
            self._add(now_ms, INFO, "ENROLLED", passenger_id=pid, uid_last4=result.get("uid_last4"),
                      passenger_type=result.get("passenger_type"), balance=result.get("balance"),
                      last4_conflict=result.get("last4_conflict", False))
        elif code == "REFUNDED":
            self._add(now_ms, INFO, "REFUNDED", passenger_id=pid, stop=stop, refund=result.get("refund"),
                      fare=result.get("fare"), old_fare=result.get("old_fare"), balance=result.get("balance"))
        elif code == "ENROLL_DUPLICATE":
            self._add(now_ms, INFO, "ENROLL_DUPLICATE", passenger_id=pid, uid_last4=result.get("uid_last4"))
        elif code in _SYSTEM_ERRORS:
            self._add(now_ms, ERROR, code, passenger_id=pid, stop=stop, error=result.get("error"))

        if code != "UNKNOWN_CARD":
            self._unknown = None
        if code != "INVALID_UID":
            self._read_err = None
        added = self.next_id - before
        return self.alerts[-added:] if added else []

    def view(self, now_ms):
        out = []
        for a in reversed(self.alerts):  # 最新在前
            b = dict(a)
            b["age_ms"] = ticks_diff(now_ms, a["t_ms"])
            out.append(b)
        return {"counts": dict(self.counts), "alerts": out, "total": self.next_id - 1}

# 現場註冊新卡（候選 I07）：站務頁開啟限時註冊模式，下一張感應的卡建立新帳戶。
#
# 註冊模式只存在 RAM：逾時自動結束，一次只註冊一張卡；模式中感應的卡不會被當成乘車刷卡。
# 另外記住「最近一張未登錄卡」的 UID（只留 60 秒、只在 RAM），
# 站務頁可以直接把剛剛刷過的陌生卡註冊起來，不必再感應一次。
# 真正建立帳戶由 TicketingService.enroll() 負責（和交易一樣經過存檔與回滾）。

try:
    from time import ticks_diff, ticks_add
except ImportError:  # CPython 測試環境
    def ticks_diff(a, b):
        return a - b

    def ticks_add(a, b):
        return a + b


class Enrollment:
    def __init__(self, timeout_ms=30000, unknown_keep_ms=60000):
        self.timeout_ms = timeout_ms
        self.unknown_keep_ms = unknown_keep_ms
        self._active = False
        self._until = 0
        self.ptype = None
        self.balance = 0
        self._unknown = None      # (uid, 時間)
        self.last_result = None   # 最近一次註冊結果（供站務頁顯示）

    def start(self, ptype, balance, now_ms):
        self._active = True
        self._until = ticks_add(now_ms, self.timeout_ms)
        self.ptype = ptype
        self.balance = balance
        self.last_result = None

    def cancel(self):
        self._active = False

    def active(self, now_ms):
        if self._active and ticks_diff(now_ms, self._until) >= 0:
            self._active = False   # 逾時
        return self._active

    def take(self, now_ms):
        """註冊模式中感應到卡片時呼叫：結束模式並回傳 (票種, 初始餘額)。"""
        if not self.active(now_ms):
            return None
        self._active = False
        return self.ptype, self.balance

    def note_unknown(self, uid, now_ms):
        self._unknown = (uid, now_ms)

    def last_unknown(self, now_ms):
        u = self._unknown
        if u is None or ticks_diff(now_ms, u[1]) > self.unknown_keep_ms:
            return None
        return u[0]

    def forget_unknown(self):
        self._unknown = None

    def view(self, now_ms):
        act = self.active(now_ms)
        u = self.last_unknown(now_ms)
        return {
            "active": act,
            "remaining_ms": ticks_diff(self._until, now_ms) if act else None,
            "type": self.ptype if act else None,
            "balance": self.balance if act else None,
            "last_unknown_last4": u[-4:] if u else None,
            "last_result": self.last_result,
        }

    def oled_line(self, now_ms):
        if not self.active(now_ms):
            return None
        s = (ticks_diff(self._until, now_ms) + 999) // 1000
        return "ENROLL: TAP %ds" % s

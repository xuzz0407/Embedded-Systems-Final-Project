# RC522 讀卡包裝（F1）。
#
# CardPresenceTracker 是純邏輯，可在電腦端測試：
# 卡片持續貼著只算一次感應；連續 absent_polls 次讀不到才視為移開，
# 移開後再貼上才會再次觸發（規格 4.1 節、T05）。
#
# RfidReader 把底層驅動的例外吞掉，避免讀卡錯誤中斷主迴圈。

from core.passenger import normalize_uid


class CardPresenceTracker:
    def __init__(self, absent_polls=5):
        self.absent_polls = absent_polls
        self.current = None
        self.misses = 0

    def update(self, uid):
        """每次輪詢呼叫一次；uid 為正規化字串或 None。
        回傳值：新感應到的 uid（需交給核心處理），否則 None。
        """
        if uid is None:
            if self.current is not None:
                self.misses += 1
                if self.misses >= self.absent_polls:
                    self.current = None
                    self.misses = 0
            return None

        self.misses = 0
        if uid == self.current:
            return None
        # 新卡，或換了一張不同的卡
        self.current = uid
        return uid


class RfidReader:
    def __init__(self, driver, absent_polls=5):
        """driver：需提供 read_uid() -> bytes 或 None（例如 drivers.mfrc522.MFRC522）。"""
        self.driver = driver
        self.tracker = CardPresenceTracker(absent_polls)
        self.errors = 0

    def poll(self):
        """回傳新感應到的 UID 字串；沒有新感應回傳 None。"""
        try:
            raw = self.driver.read_uid()
            uid = normalize_uid(raw) if raw else None
        except Exception:
            self.errors += 1
            uid = None
        return self.tracker.update(uid)

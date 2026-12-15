# 熱點備援（候選 I25 的精簡版）：手機熱點連不上一段時間後，改由 Pico 自己開 AP。
#
# 判斷邏輯是純函式，可在電腦端測試；實際切換（network.WLAN）在 main.py。
# 一旦切到 AP 就維持到重開機：不再嘗試連熱點，避免 STA 掃描干擾 AP 頻道、
# 也避免網址在展示中途變來變去。

try:
    from time import ticks_diff
except ImportError:  # CPython 測試環境
    def ticks_diff(a, b):
        return a - b

MIN_AP_PASSWORD = 8  # WPA2 密碼至少 8 個字元


def ap_password_ok(pw):
    return isinstance(pw, str) and len(pw) >= MIN_AP_PASSWORD


class FallbackPolicy:
    def __init__(self, after_ms=30000, enabled=True):
        self.after_ms = after_ms
        self.enabled = enabled
        self.down_since = None
        self.fallen = False

    def update(self, sta_connected, now_ms):
        """每次檢查連線狀態時呼叫；需要切換到 AP 的那一次回傳 True（只會回傳一次）。"""
        if self.fallen or not self.enabled:
            return False
        if sta_connected:
            self.down_since = None
            return False
        if self.down_since is None:
            self.down_since = now_ms
        if ticks_diff(now_ms, self.down_since) >= self.after_ms:
            self.fallen = True
            return True
        return False

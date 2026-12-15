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
#
# 到站預估（ETA）：記錄每一站在自動模式下「實際停了多久」（含刷卡延長），
# 以指數移動平均（EMA）學習各站的平均停站時間，用來預估之後各站的到站時間。
# 人多的站停得久，預估也會跟著變長；學習資料只在 RAM，重開機重新學。
#
# 統計預測停站：到站時用營運統計（core/forecast.py）預測這一站大概幾個人上下車，
# 每預測 1 人就多停 predict_ms_per_person，總停站一樣不超過 max_dwell_ms。
# 預測只決定「一開始給多少時間」；實際有人刷卡時照樣延長。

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
    def __init__(self, dwell_ms=8000, extend_ms=3000, max_dwell_ms=20000, retry_ms=2000, enabled=False,
                 ema_alpha=0.4, predict_ms_per_person=0):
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
        self.ema_alpha = ema_alpha
        self.learned = {}       # 站序 → 學到的平均停站毫秒數
        self.samples = {}       # 站序 → 樣本數
        self._observe = False   # 這一站是否全程在自動模式下（才拿來學習）
        self.predict_ms_per_person = predict_ms_per_person
        self.prediction = None  # 本站到站時的預測（core.forecast.predict_stop 的結果）
        self.predict_extra_ms = 0

    # ------------------------------------------------------------------
    def _restart(self, now_ms, extra_ms=0):
        self._arrived = now_ms
        dwell = self.dwell_ms + extra_ms
        if dwell > self.max_dwell_ms:
            dwell = self.max_dwell_ms
        if dwell < self.dwell_ms:
            dwell = self.dwell_ms
        self.predict_extra_ms = dwell - self.dwell_ms
        self._deadline = ticks_add(now_ms, dwell)
        self.extensions = 0

    def _learn(self, idx, observed_ms):
        old = self.learned.get(idx)
        if old is None:
            self.learned[idx] = observed_ms
        else:
            self.learned[idx] = int(old + self.ema_alpha * (observed_ms - old))
        self.samples[idx] = self.samples.get(idx, 0) + 1

    def expected_dwell(self, idx):
        return self.learned.get(idx, self.dwell_ms)

    def set_mode(self, mode, now_ms):
        if mode not in (AUTO, MANUAL):
            raise ValueError("mode")
        self._observe = False
        self.enabled = mode == AUTO
        self.paused = False
        self._key = None        # 下一次 tick 重新開始倒數
        return self.view(now_ms)

    def set_paused(self, paused, now_ms):
        self.paused = bool(paused)
        self._observe = False
        if not self.paused:
            self._key = None    # 繼續時重新倒數，避免一恢復就立刻發車
        return self.view(now_ms)

    def _predict_extra(self, idx, predict):
        self.prediction = None
        if predict is None or self.predict_ms_per_person <= 0 or not self.enabled or self.terminal:
            return 0
        try:
            p = predict(idx)
        except Exception:
            return 0  # 預測失敗不影響行駛，照預設停站時間
        self.prediction = p
        if not p:
            return 0
        return int(p["total"] * self.predict_ms_per_person)

    def tick(self, now_ms, status, predict=None):
        """主迴圈定期呼叫；需要推站時回傳 True（由呼叫端執行 advance_stop）。
        predict(站序) 可選，回傳該站上下車預測，用來決定到站時的停站時間。"""
        key = (status["run_id"], status["current_stop_index"])
        self.terminal = bool(status["is_terminal"])
        if key != self._key:
            old = self._key
            if (self._observe and old is not None and old[0] == key[0] and key[1] == old[1] + 1):
                # 自動模式下從上一站正常開到下一站：上一站的停站時間拿來學習
                self._learn(old[1], ticks_diff(now_ms, self._arrived))
            self._key = key
            self._restart(now_ms, self._predict_extra(key[1], predict))
            # 開機／切換模式後的第一站不知道真正到站時間，不拿來學習
            self._observe = self.enabled and not self.paused and old is not None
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

    def eta_ms(self, now_ms, n_stops):
        """各站預估還要多久到（毫秒）；已過站與目前站為 None。只在自動行駛中提供。"""
        if not self.enabled or self.paused or self.terminal or self._key is None:
            return None
        cur = self._key[1]
        out = [None] * n_stops
        t = self.remaining_ms(now_ms)
        for j in range(cur + 1, n_stops):
            out[j] = t
            t += self.expected_dwell(j)
        return out

    def view(self, now_ms, n_stops=None):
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
            "eta_ms": self.eta_ms(now_ms, n_stops) if n_stops else None,
            "learned_ms": [self.learned.get(i) for i in range(n_stops)] if n_stops else None,
            "prediction": self.prediction if phase == "dwell" else None,
            "predict_extra_ms": self.predict_extra_ms if phase == "dwell" else 0,
            "predict_ms_per_person": self.predict_ms_per_person,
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

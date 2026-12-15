# LED、蜂鳴器與按鈕（F5 額外回饋、F2 站點推進輸入）。
#
# 所有提示都以 asyncio 協程執行，不阻塞讀卡。
# 成功提示只在核心回傳 ok=True（交易已保存）後才觸發。
# ButtonDebouncer 為純邏輯，可在電腦端測試。
# 蜂鳴器頻率、音長、觸發極性尚未以實物確認。

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

try:
    from time import ticks_diff
except ImportError:
    def ticks_diff(a, b):
        return a - b


class ButtonDebouncer:
    """輸入 raw_pressed（True = 按下）與時間，穩定 debounce_ms 後回報一次按下事件。"""

    def __init__(self, debounce_ms=50):
        self.debounce_ms = debounce_ms
        self.stable = False
        self.candidate = False
        self.changed_at = 0

    def update(self, raw_pressed, now_ms):
        if raw_pressed != self.candidate:
            self.candidate = raw_pressed
            self.changed_at = now_ms
            return False
        if self.candidate != self.stable and ticks_diff(now_ms, self.changed_at) >= self.debounce_ms:
            self.stable = self.candidate
            return self.stable  # 只在「變成按下」時回報 True
        return False


class Feedback:
    def __init__(self, green, red, buzzer_pwm=None, led_on_ms=800,
                 ok_tones=None, fail_tones=None, active_high=True, warn_tones=None):
        """green / red：machine.Pin 輸出；buzzer_pwm：machine.PWM 或 None。"""
        self.green = green
        self.red = red
        self.pwm = buzzer_pwm
        self.led_on_ms = led_on_ms
        self.ok_tones = ok_tones or []
        self.fail_tones = fail_tones or []
        self.warn_tones = warn_tones or self.ok_tones
        self.active_high = active_high
        self._busy = False
        self.green.value(0)
        self.red.value(0)
        self._silence()

    def _silence(self):
        if self.pwm is None:
            return
        # 低電位觸發的模組需輸出高電位才會靜音
        self.pwm.duty_u16(0 if self.active_high else 65535)

    def _tone(self, freq):
        if self.pwm is None:
            return
        if freq <= 0:
            self._silence()
            return
        self.pwm.freq(freq)
        self.pwm.duty_u16(32768)

    def signal(self, ok, warn=False):
        """觸發一次成功／失敗提示（背景執行，立即返回）。提示進行中再觸發則略過聲音。
        warn=True：成功但需要注意（例如上車後滿載），綠燈與紅燈一起亮，並播放 warn_tones。"""
        led = self.green if ok else self.red
        asyncio.create_task(self._blink(led))
        if ok and warn:
            asyncio.create_task(self._blink(self.red))
        if not self._busy:
            if ok:
                tones = self.warn_tones if warn else self.ok_tones
            else:
                tones = self.fail_tones
            asyncio.create_task(self._beep(tones))

    async def _blink(self, led):
        led.value(1)
        await asyncio.sleep_ms(self.led_on_ms)
        led.value(0)

    async def _beep(self, tones):
        self._busy = True
        try:
            for freq, ms in tones:
                self._tone(freq)
                await asyncio.sleep_ms(ms)
        finally:
            self._silence()
            self._busy = False

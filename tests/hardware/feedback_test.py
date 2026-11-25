# P3：LED、蜂鳴器與按鈕測試。確認蜂鳴器觸發極性（config.BUZZER_ACTIVE_HIGH）。
import asyncio
from machine import Pin, PWM

import config
from drivers.feedback import Feedback, ButtonDebouncer
import time

fb = Feedback(Pin(config.PIN_LED_GREEN, Pin.OUT), Pin(config.PIN_LED_RED, Pin.OUT),
              PWM(Pin(config.PIN_BUZZER)), config.LED_ON_MS, config.BUZZER_OK, config.BUZZER_FAIL,
              config.BUZZER_ACTIVE_HIGH)
btn = Pin(config.PIN_BUTTON, Pin.IN, Pin.PULL_UP)


async def main():
    print("成功提示（綠燈 + 兩聲）")
    fb.signal(True)
    await asyncio.sleep_ms(1500)
    print("失敗提示（紅燈 + 長音）")
    fb.signal(False)
    await asyncio.sleep_ms(1500)
    print("按按鈕測試，每次按下應只印一次（Ctrl-C 結束）")
    deb = ButtonDebouncer(config.BUTTON_DEBOUNCE_MS)
    n = 0
    while True:
        if deb.update(btn.value() == 0, time.ticks_ms()):
            n += 1
            print("按下", n)
        await asyncio.sleep_ms(config.BUTTON_POLL_MS)

asyncio.run(main())

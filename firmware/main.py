# 裝置啟動、事件迴圈及服務組裝。
#
# 單核心 asyncio：RFID 輪詢、按鈕、OLED、Wi-Fi 與 HTTP 各自是一個協程，
# 所有狀態寫入都經由 TicketingService 的同步方法（見 core/transaction.py 的序列化說明）。
# 任一硬體初始化失敗只會停用該模組，其餘功能照常運作；
# Wi-Fi 連不上也不影響本地刷卡、計費與儲存（規格 T14）。
#
# 2026-12-08 已在 Pico 2 W（MicroPython 1.29）實機開機驗證。

import gc
import time

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

import config
from core.transaction import TicketingService
from core.monitor import Monitor
from core.autopilot import AutoPilot
from core.enroll import Enrollment
from storage.repository import JsonRepository

try:
    import secrets  # 不進版控；由 secrets.example.py 複製修改
except ImportError:
    secrets = None


def log(*args):
    print("[%d]" % time.ticks_ms(), *args)


class App:
    def __init__(self):
        repo = JsonRepository(config.DATA_DIR, config.SNAPSHOT_NAME)
        self.service = TicketingService(repo, config)
        self.monitor = Monitor()  # 異常提醒，只存 RAM
        self.enroll = Enrollment(getattr(config, "ENROLL_TIMEOUT_MS", 30000))
        self.autopilot = AutoPilot(getattr(config, "AUTO_DWELL_MS", 8000), getattr(config, "AUTO_EXTEND_MS", 3000),
                                   getattr(config, "AUTO_MAX_DWELL_MS", 20000),
                                   enabled=getattr(config, "AUTO_MODE_DEFAULT", False),
                                   predict_ms_per_person=getattr(config, "AUTO_PREDICT_MS_PER_PERSON", 0))
        self._fc_key = None     # 下一站預測的快取鍵（站點或交易序號改變才重算）
        self._fc_line = ""
        log("state loaded from:", repo.last_load_source or "seed (new)")
        self.rfid = None
        self.display = None
        self.feedback = None
        self.button = None
        self.wifi_ip = None
        self._init_hardware()

    # ------------------------------------------------------------------
    def _init_hardware(self):
        from machine import Pin, SPI, I2C, PWM

        try:
            from drivers.mfrc522 import MFRC522
            from drivers.rfid import RfidReader
            spi = SPI(config.RFID_SPI_ID, baudrate=config.RFID_SPI_BAUDRATE, polarity=0, phase=0,
                      sck=Pin(config.PIN_RFID_SCK), mosi=Pin(config.PIN_RFID_MOSI),
                      miso=Pin(config.PIN_RFID_MISO))
            dev = MFRC522(spi, Pin(config.PIN_RFID_CS, Pin.OUT), Pin(config.PIN_RFID_RST, Pin.OUT))
            log("RC522 version: 0x%02X" % dev.version())
            self.rfid = RfidReader(dev, config.RFID_ABSENT_POLLS)
        except Exception as e:
            log("RFID init failed:", e)

        try:
            from drivers.sh1106 import SH1106
            from drivers.display import Display
            i2c = I2C(config.OLED_I2C_ID, sda=Pin(config.PIN_OLED_SDA), scl=Pin(config.PIN_OLED_SCL),
                      freq=config.OLED_I2C_FREQ)
            oled = SH1106(i2c, config.OLED_I2C_ADDR, config.OLED_WIDTH, config.OLED_HEIGHT,
                          config.OLED_COLUMN_OFFSET)
            self.display = Display(oled, config.RESULT_SCREEN_MS,
                                   getattr(config, "LOW_BALANCE_WARN", 0))
        except Exception as e:
            log("OLED init failed:", e)

        try:
            from drivers.feedback import Feedback
            pwm = PWM(Pin(config.PIN_BUZZER))
            self.feedback = Feedback(Pin(config.PIN_LED_GREEN, Pin.OUT), Pin(config.PIN_LED_RED, Pin.OUT),
                                     pwm, config.LED_ON_MS, config.BUZZER_OK, config.BUZZER_FAIL,
                                     config.BUZZER_ACTIVE_HIGH, getattr(config, "BUZZER_FULL", None))
        except Exception as e:
            log("feedback init failed:", e)

        try:
            self.button = Pin(config.PIN_BUTTON, Pin.IN, Pin.PULL_UP)
        except Exception as e:
            log("button init failed:", e)

    # ------------------------------------------------------------------
    def on_result(self, result):
        log("result:", result)
        now = time.ticks_ms()
        try:
            self.monitor.record(result, now)
            self.autopilot.on_result(result, now)
        except Exception as e:
            log("monitor error:", e)
        if self.display is not None:
            try:
                self.display.show_result(result, time.ticks_ms())
            except Exception as e:
                log("display error:", e)
        if self.feedback is not None:
            self.feedback.signal(result.get("ok", False), bool(result.get("full")))

    async def rfid_task(self):
        while True:
            uid = self.rfid.poll()
            if uid is not None:
                now = time.ticks_ms()
                params = self.enroll.take(now)
                if params is not None:
                    # 註冊模式：這張卡用來開新帳戶，不當成乘車刷卡
                    result = self.service.enroll(uid, params[0], params[1])
                    self.enroll.last_result = result
                    self.enroll.forget_unknown()
                else:
                    result = self.service.tap(uid)
                    if result.get("code") == "UNKNOWN_CARD":
                        self.enroll.note_unknown(uid, now)
                self.on_result(result)
            await asyncio.sleep_ms(config.RFID_POLL_MS)

    async def button_task(self):
        # 站點推進（Q1 暫定：實體按鈕為核心方式）
        from drivers.feedback import ButtonDebouncer
        deb = ButtonDebouncer(config.BUTTON_DEBOUNCE_MS)
        while True:
            pressed = self.button.value() == 0  # PULL_UP：按下為 0
            if deb.update(pressed, time.ticks_ms()):
                self.on_result(self.service.advance_stop())
            await asyncio.sleep_ms(config.BUTTON_POLL_MS)

    async def display_task(self):
        while True:
            try:
                now = time.ticks_ms()
                line = self.enroll.oled_line(now) or self.autopilot.oled_line(now)
                status = self.service.status()
                self.display.tick(now, status, self.wifi_ip, line, self._forecast_line(status))
            except Exception as e:
                log("display error:", e)
            await asyncio.sleep_ms(100)

    def _forecast_line(self, status):
        """OLED 的下一站預測（例如 NEXT C OFF2 ON1）；只在站點或交易改變時重算。"""
        key = (status["run_id"], status["current_stop_index"], status["last_sequence"])
        if key != self._fc_key:
            self._fc_key = key
            from core import forecast
            p = self.service.forecast_next()
            nxt = status["current_stop_index"] + 1
            self._fc_line = forecast.oled_line(status["stops"][nxt], p) if p else ""
        return self._fc_line

    async def autopilot_task(self):
        """自動行駛：停站倒數結束時推進一站（與按鈕呼叫同一個 advance_stop）。"""
        while True:
            try:
                if self.autopilot.tick(time.ticks_ms(), self.service.status(), self.service.forecast):
                    self.on_result(self.service.advance_stop())
            except Exception as e:
                log("autopilot error:", e)
            await asyncio.sleep_ms(100)

    async def _ensure_http(self):
        if self._http_started:
            return
        try:
            await self.start_http()
            self._http_started = True
        except Exception as e:  # 下一輪再試，不讓 Wi-Fi 監控協程結束
            log("HTTP server start failed:", e)

    async def _start_ap(self, network, sta=None):
        """熱點備援：關掉 STA，改由 Pico 開 AP（維持到重開機）。"""
        ap_ssid = getattr(secrets, "AP_SSID", "") or "BUS-R1"
        ap_pw = getattr(secrets, "AP_PASSWORD", "")
        if sta is not None:
            try:
                sta.disconnect()
                sta.active(False)
            except Exception:
                pass
        ap = network.WLAN(network.AP_IF)
        try:
            ap.config(essid=ap_ssid, password=ap_pw)
        except Exception:
            ap.config(ssid=ap_ssid, key=ap_pw)
        ap.active(True)
        waited = 0
        while not ap.active() and waited < 5000:
            await asyncio.sleep_ms(100)
            waited += 100
        ip = ap.ifconfig()[0]
        self.wifi_ip = "AP " + ip
        log("Wi-Fi fallback: own AP", ap_ssid, "IP:", ip)
        while True:
            await self._ensure_http()
            if self._http_started:
                return
            await asyncio.sleep_ms(2000)

    async def wifi_task(self):
        """非阻塞連線；失敗時定期重試，期間刷卡照常運作。
        連不上熱點超過 AP_FALLBACK_AFTER_MS 且 secrets.py 有 AP_PASSWORD 時，改開自己的 AP。"""
        from drivers.netpolicy import FallbackPolicy, ap_password_ok
        ssid = getattr(secrets, "WIFI_SSID", "") if secrets else ""
        ap_ok = ap_password_ok(getattr(secrets, "AP_PASSWORD", "") if secrets else "")
        self._http_started = False
        if not ssid and not ap_ok:
            log("Wi-Fi disabled: secrets.py missing or WIFI_SSID empty")
            return
        import network
        if not ssid:
            await self._start_ap(network)
            return
        policy = FallbackPolicy(getattr(config, "AP_FALLBACK_AFTER_MS", 30000), ap_ok)
        wlan = network.WLAN(network.STA_IF)
        wlan.active(True)
        server_started = False
        while True:
            if not wlan.isconnected():
                self.wifi_ip = None
                log("Wi-Fi connecting to", ssid)
                try:
                    wlan.disconnect()  # 清掉上一次未完成的連線嘗試
                except Exception:
                    pass
                try:
                    wlan.connect(ssid, getattr(secrets, "WIFI_PASSWORD", ""))
                except Exception as e:
                    log("Wi-Fi connect error:", e)
                waited = 0
                while not wlan.isconnected() and waited < config.WIFI_RETRY_MS:
                    await asyncio.sleep_ms(250)
                    waited += 250
            if policy.update(wlan.isconnected(), time.ticks_ms()):
                await self._start_ap(network, wlan)
                return
            if wlan.isconnected():
                ip = wlan.ifconfig()[0]
                if ip != self.wifi_ip:
                    self.wifi_ip = ip
                    log("Wi-Fi connected, IP:", ip)
                if not server_started:
                    await self._ensure_http()
                    server_started = self._http_started
            await asyncio.sleep_ms(2000)

    async def start_http(self):
        from web.api import Api
        from web.server import HttpServer
        token = getattr(secrets, "ADMIN_TOKEN", "") if secrets else ""
        api = Api(self.service, token, "/web/static",
                  config.API_TRANSACTIONS_DEFAULT, config.API_TRANSACTIONS_MAX,
                  self.monitor, time.ticks_ms, self.on_result, self.autopilot, self.enroll)
        server = HttpServer(api, config.HTTP_PORT, config.HTTP_MAX_REQUEST_BYTES,
                            config.HTTP_READ_TIMEOUT_MS, config.HTTP_MAX_CONNECTIONS)
        await server.start()
        log("HTTP server on port", config.HTTP_PORT)

    async def run(self):
        if self.rfid is not None:
            asyncio.create_task(self.rfid_task())
        if self.button is not None:
            asyncio.create_task(self.button_task())
        if self.display is not None:
            asyncio.create_task(self.display_task())
        asyncio.create_task(self.autopilot_task())
        asyncio.create_task(self.wifi_task())
        while True:
            gc.collect()
            await asyncio.sleep_ms(5000)


def main():
    app = App()
    asyncio.run(app.run())


main()

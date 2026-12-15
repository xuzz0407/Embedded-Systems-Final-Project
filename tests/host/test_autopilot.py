# 自動行駛（I11 自適應停站）
import json

from core.autopilot import AutoPilot
from web.api import Api
from drivers.display import idle_lines, MAX_COLS
from helpers import make_service, advance_to, UID1, UID2

TOKEN = "secret-123"
ADMIN = {"x-admin-token": TOKEN}


def run(ap, svc, t0, t1, step=100):
    """模擬 main.autopilot_task：每 step 毫秒 tick 一次，需要時推站。回傳推站次數。"""
    n = 0
    t = t0
    while t <= t1:
        if ap.tick(t, svc.status()):
            r = svc.advance_stop()
            ap.on_result(r, t)
            n += 1
        t += step
    return n


def test_manual_mode_never_advances():
    svc, ap = make_service(), AutoPilot(enabled=False)
    assert run(ap, svc, 0, 60000) == 0
    assert ap.oled_line(0) is None


def test_auto_advances_after_dwell():
    svc, ap = make_service(), AutoPilot(dwell_ms=8000, enabled=True)
    assert run(ap, svc, 0, 7900) == 0
    assert run(ap, svc, 8000, 8000) == 1
    assert svc.status()["current_stop"] == "B"


def test_taps_extend_dwell_with_cap():
    svc, ap = make_service(), AutoPilot(dwell_ms=8000, extend_ms=3000, max_dwell_ms=12000, enabled=True)
    ap.tick(0, svc.status())
    ap.on_result(svc.tap(UID1), 1000)     # 8s → 11s
    assert ap.extensions == 1 and ap.remaining_ms(1000) == 10000
    ap.on_result(svc.tap(UID2), 2000)     # 想延到 14s，但上限 12s
    assert ap.extensions == 2 and ap.remaining_ms(2000) == 10000
    ap.on_result(svc.tap(UID1), 3000)     # 已達上限：不再延長（同站重複刷卡本來就不算）
    assert ap.extensions == 2
    assert run(ap, svc, 3000, 11900) == 0
    assert run(ap, svc, 12000, 12000) == 1


def test_failed_taps_do_not_extend():
    svc, ap = make_service(), AutoPilot(enabled=True)
    ap.tick(0, svc.status())
    ap.on_result(svc.tap("DEADBEEF"), 100)
    assert ap.extensions == 0


def test_never_auto_clears_terminal():
    svc, ap = make_service(), AutoPilot(dwell_ms=1000, enabled=True)
    svc.tap(UID1)
    assert run(ap, svc, 0, 10000) == 4     # A→B→C→D→E
    assert svc.status()["is_terminal"]
    assert run(ap, svc, 10000, 60000) == 0  # 終點停住，不自動清車扣款
    assert ap.oled_line(60000) == "END: PRESS BTN"
    assert svc.passengers()[0]["state"] == "ON_BUS"


def test_manual_press_restarts_countdown():
    svc, ap = make_service(), AutoPilot(dwell_ms=8000, enabled=True)
    ap.tick(0, svc.status())
    svc.advance_stop()                      # 按按鈕＝立刻發車
    assert not ap.tick(5000, svc.status())  # 新站重新倒數
    assert ap.remaining_ms(5000) == 8000


def test_pause_and_resume():
    svc, ap = make_service(), AutoPilot(dwell_ms=1000, enabled=True)
    ap.tick(0, svc.status())
    ap.set_paused(True, 500)
    assert run(ap, svc, 500, 10000) == 0
    assert ap.oled_line(10000) == "AUTO PAUSED"
    ap.set_paused(False, 10000)
    assert run(ap, svc, 10000, 10900) == 0  # 繼續後重新倒數，不會立刻發車
    assert run(ap, svc, 11000, 11000) == 1


def test_retry_backoff_when_advance_fails():
    svc, ap = make_service(), AutoPilot(dwell_ms=1000, retry_ms=2000, enabled=True)
    ap.tick(0, svc.status())
    assert ap.tick(1000, svc.status())      # 假設推站失敗，站點沒變
    assert not ap.tick(1100, svc.status())  # 不會每 100 ms 狂試
    assert ap.tick(3000, svc.status())


def test_oled_line_fits():
    svc, ap = make_service(), AutoPilot(dwell_ms=20000, enabled=True)
    ap.tick(0, svc.status())
    for _ in range(5):
        ap.on_result({"ok": True, "code": "BOARDED"}, 0)
    line = ap.oled_line(0)
    assert line.startswith("AUTO DEP") and len(line) <= MAX_COLS
    lines = idle_lines(svc.status(), "192.168.43.10", line)
    assert lines[1] == line and all(len(x) <= MAX_COLS for x in lines)


def test_api_auto_switch_and_status():
    svc, ap = make_service(), AutoPilot(enabled=True)
    api = Api(svc, TOKEN, "/web/static", clock=lambda: 0, autopilot=ap)
    st = json.loads(api.handle("GET", "/api/status", {}, b"").body)
    assert st["auto"]["mode"] == "auto"
    assert api.handle("POST", "/api/auto", {}, b'{"mode":"manual"}').status == 401
    resp = api.handle("POST", "/api/auto", ADMIN, b'{"mode":"manual"}')
    assert resp.status == 200 and json.loads(resp.body)["mode"] == "manual" and not ap.enabled
    assert api.handle("POST", "/api/auto", ADMIN, b'{"mode":"fast"}').status == 400
    api.handle("POST", "/api/auto", ADMIN, b'{"mode":"auto"}')
    data = json.loads(api.handle("POST", "/api/auto", ADMIN, b'{"paused":true}').body)
    assert data["paused"] and data["phase"] == "paused"
    plain = Api(svc, TOKEN, "/web/static")
    assert "auto" not in json.loads(plain.handle("GET", "/api/status", {}, b"").body)
    assert plain.handle("POST", "/api/auto", ADMIN, b'{"mode":"auto"}').status == 404

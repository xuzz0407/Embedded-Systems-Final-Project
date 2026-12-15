# 統計預測停站：用起訖點統計預測上下車人數，並調整自動行駛的停站時間
import json

from core import forecast
from core.autopilot import AutoPilot
from web.api import Api
from drivers.display import idle_lines, MAX_COLS
from helpers import make_service, advance_to, UID1, UID2

TOKEN = "secret-123"


def close(a, b):
    return abs(a - b) < 0.051


def one_run(svc, rides):
    """跑完一整趟：rides = [(uid, 上車站序, 下車站序)]，最後在終點清車開新一趟。"""
    n = len(svc.status()["stops"])
    for idx in range(n):
        if svc.status()["current_stop_index"] != idx:
            advance_to(svc, idx)
        for uid, b, a in rides:
            if idx == b or idx == a:
                svc.tap(uid)
    r = svc.advance_stop()
    assert r["code"] == "NEW_RUN"


def test_hazard_is_conditional_share():
    row = [0, 0, 2, 1, 1]
    assert close(forecast.alight_hazard(row, 2), 0.5)   # 坐到 C 的 4 人中有 2 人在 C 下
    assert close(forecast.alight_hazard(row, 3), 0.5)   # 坐到 D 的 2 人中有 1 人在 D 下
    assert close(forecast.alight_hazard(row, 4), 1.0)
    assert forecast.alight_hazard([0, 0, 0, 0, 0], 2) is None


def test_no_history_uses_even_prior():
    od = [[0] * 5 for _ in range(5)]
    p = forecast.predict_stop(od, [0] * 5, 0, [0], 2)
    assert close(p["alight"], 0.3)   # 剩 C、D、E 三站，各 1/3
    assert p["board"] == 0 and p["prior"] is True
    assert forecast.predict_stop(od, [0] * 5, 0, [], 9) is None


def test_service_forecast_learns_from_history():
    svc = make_service()
    for _ in range(2):
        one_run(svc, [(UID1, 0, 2)])          # P001：A 上、C 下，連續兩趟
    # 到站當下（還沒人刷卡）預測 A 站：每趟平均 1 人上車
    assert close(svc.forecast(0)["board"], 1.0)
    svc.tap(UID1)                             # 第三趟在 A 上車
    f1 = svc.forecast(1)
    f2 = svc.forecast(2)
    assert close(f1["alight"], 0.0)           # 過去從 A 上車的人都不在 B 下
    assert close(f2["alight"], 1.0)           # 都在 C 下
    assert f2["prior"] is False and f2["runs"] == 2
    assert close(f1["board"], 0.0)


def test_forecast_only_counts_people_on_board():
    svc = make_service()
    one_run(svc, [(UID1, 0, 2), (UID2, 1, 3)])
    advance_to(svc, 1)
    f = svc.forecast(2)
    assert close(f["alight"], 0.0)            # 車上沒人
    assert close(f["board"], 0.0)             # C 站過去沒人上車


def test_terminal_has_no_next_and_no_boarding():
    svc = make_service()
    svc.tap(UID1)
    advance_to(svc, 4)
    assert svc.forecast_next() is None
    f = svc.forecast(4)
    assert close(f["alight"], 1.0) and f["board"] == 0


def test_forecast_does_not_change_state():
    svc = make_service()
    one_run(svc, [(UID1, 0, 2)])
    svc.tap(UID1)
    before = json.loads(json.dumps(svc.state))
    svc.forecast(2)
    svc.forecast_next()
    assert json.loads(json.dumps(svc.state)) == before


def test_autopilot_adds_predicted_dwell():
    calls = []

    def predict(idx):
        calls.append(idx)
        return {"stop_index": idx, "alight": 1.0, "board": 0.5, "total": 1.5, "runs": 2, "prior": False}

    svc = make_service()
    ap = AutoPilot(dwell_ms=8000, max_dwell_ms=20000, enabled=True, predict_ms_per_person=2000)
    assert ap.tick(0, svc.status(), predict) is False
    assert calls == [0]
    assert ap.remaining_ms(0) == 11000        # 8 秒＋1.5 人 × 2 秒
    v = ap.view(0, 5)
    assert v["predict_extra_ms"] == 3000 and v["prediction"]["alight"] == 1.0
    assert ap.tick(10900, svc.status(), predict) is False
    assert ap.tick(11000, svc.status(), predict) is True


def test_predicted_dwell_is_capped():
    svc = make_service()
    ap = AutoPilot(dwell_ms=8000, max_dwell_ms=12000, enabled=True, predict_ms_per_person=2000)
    ap.tick(0, svc.status(), lambda i: {"alight": 9, "board": 9, "total": 18.0})
    assert ap.remaining_ms(0) == 12000


def test_prediction_off_or_failing_keeps_default():
    svc = make_service()
    ap = AutoPilot(dwell_ms=8000, enabled=True, predict_ms_per_person=0)
    ap.tick(0, svc.status(), lambda i: {"total": 5.0})
    assert ap.remaining_ms(0) == 8000 and ap.view(0)["prediction"] is None

    def boom(i):
        raise ValueError("x")

    ap2 = AutoPilot(dwell_ms=8000, enabled=True, predict_ms_per_person=2000)
    ap2.tick(0, svc.status(), boom)
    assert ap2.remaining_ms(0) == 8000


def test_manual_mode_does_not_predict():
    svc = make_service()
    ap = AutoPilot(enabled=False, predict_ms_per_person=2000)
    ap.tick(0, svc.status(), lambda i: {"total": 5.0})
    assert ap.view(0)["prediction"] is None and ap.view(0)["predict_extra_ms"] == 0


def test_oled_forecast_line_fits():
    p = {"alight": 1.6, "board": 0.4}
    assert forecast.oled_line("C", p) == "NEXT C OFF2 ON0"
    assert forecast.oled_line("C", None) == ""
    svc = make_service()
    lines = idle_lines(svc.status(), "192.168.4.1", "AUTO DEP 8s", "NEXT B OFF0 ON1")
    assert "NEXT B OFF0 ON1" in lines
    assert all(len(x) <= MAX_COLS for x in lines) and len(lines) <= 8


def test_status_api_has_forecast_next():
    svc = make_service()
    one_run(svc, [(UID1, 0, 2)])
    svc.tap(UID1)
    api = Api(svc, TOKEN, "/static", 20, 50)
    r = api.handle("GET", "/api/status", {}, b"")
    body = json.loads(r.body)
    assert body["forecast_next"]["stop_index"] == 1
    assert close(body["forecast_next"]["alight"], 0.0)

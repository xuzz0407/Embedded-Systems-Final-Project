# 漏刷卡更正退款（I02）
import json

from core.monitor import Monitor
from web.api import Api
from helpers import make_service, advance_to, MemoryRepo, UID1, UID2

TOKEN = "secret-123"
ADMIN = {"x-admin-token": TOKEN}


def auto_clear(svc, *uids):
    for u in uids:
        svc.tap(u)                     # A 站上車
    advance_to(svc, 4)
    r = svc.advance_stop()             # 終點清車：自動結算 A→E
    assert r["code"] == "NEW_RUN"
    return r


def test_auto_trip_recorded_with_options():
    svc = make_service()
    auto_clear(svc, UID1)
    trips = svc.auto_trips()
    assert len(trips) == 1
    t = trips[0]
    assert t["passenger_id"] == "P001" and t["fare"] == 30 and not t["corrected"]
    assert t["boarding_stop"] == "A" and t["alighting_stop"] == "E"
    assert [(o["stop"], o["fare"], o["refund"]) for o in t["options"]] == [("B", 15, 15), ("C", 20, 10), ("D", 25, 5)]


def test_self_alight_not_recorded():
    svc = make_service()
    svc.tap(UID1)
    advance_to(svc, 2)
    svc.tap(UID1)
    advance_to(svc, 4)
    svc.advance_stop()
    assert svc.auto_trips() == []


def test_correct_refunds_difference_once():
    svc = make_service()
    auto_clear(svc, UID1)               # P001 100 - 30 = 70
    tid = svc.auto_trips()[0]["trip_id"]
    r = svc.correct_trip(tid, 2)        # 實際在 C 下車：20 元，退 10
    assert r["ok"] and r["code"] == "REFUNDED" and r["refund"] == 10 and r["balance"] == 80
    tx = svc.state["transactions"][-1]
    assert tx["type"] == "REFUND" and tx["amount"] == 10 and tx["trip_id"] == tid and tx["stop_id"] == "C"
    again = svc.correct_trip(tid, 1)
    assert not again["ok"] and again["code"] == "ALREADY_CORRECTED"
    assert svc.passengers()[0]["balance"] == 80
    assert svc.auto_trips()[0]["corrected"] and svc.auto_trips()[0]["refund"] == 10


def test_correct_updates_stats():
    svc = make_service()
    auto_clear(svc, UID1)
    tid = svc.auto_trips()[0]["trip_id"]
    svc.correct_trip(tid, 2)
    s = svc.stats()
    assert s["od_auto"][0][4] == 0 and s["od"][0][2] == 1
    assert s["alight"][4] == 0 and s["alight"][2] == 1
    assert s["revenue"] == 20


def test_correct_after_stats_reset_leaves_stats_alone():
    svc = make_service()
    auto_clear(svc, UID1)
    svc.reset_stats()
    svc.correct_trip(svc.auto_trips()[0]["trip_id"], 2)
    s = svc.stats()
    assert s["revenue"] == 0 and sum(s["alight"]) == 0


def test_invalid_corrections():
    svc = make_service()
    auto_clear(svc, UID1)
    tid = svc.auto_trips()[0]["trip_id"]
    assert svc.correct_trip("TR99999", 2)["code"] == "TRIP_NOT_FOUND"
    assert svc.correct_trip(tid, 0)["code"] == "INVALID_STOP"   # 上車站
    assert svc.correct_trip(tid, 4)["code"] == "INVALID_STOP"   # 終點（等於沒改）
    assert svc.correct_trip(tid, "2")["code"] == "INVALID_STOP"
    assert svc.passengers()[0]["balance"] == 70


def test_correct_rolls_back_on_save_failure():
    repo = MemoryRepo()
    svc = make_service(repo)
    auto_clear(svc, UID1)
    tid = svc.auto_trips()[0]["trip_id"]
    stats = svc.stats()
    repo.fail = True
    assert svc.correct_trip(tid, 2)["code"] == "SAVE_FAILED"
    assert svc.passengers()[0]["balance"] == 70
    assert not svc.auto_trips()[0]["corrected"] and svc.stats() == stats
    repo.fail = False
    assert svc.correct_trip(tid, 2)["ok"]


def test_auto_trips_bounded_and_persisted():
    repo = MemoryRepo()
    svc = make_service(repo)
    for i in range(12):
        svc.topup("P001", 30, "r%d" % i)   # 每趟補回車資，避免餘額不足
        auto_clear(svc, UID1)
    assert len(svc.auto_trips()) == 10
    svc2 = make_service(MemoryRepo(repo.data))
    assert len(svc2.auto_trips()) == 10


def test_old_snapshot_without_auto_trips():
    repo = MemoryRepo()
    svc = make_service(repo)
    old = json.loads(json.dumps(repo.data))
    del old["auto_trips"]
    svc2 = make_service(MemoryRepo(old))
    assert svc2.auto_trips() == []
    auto_clear(svc2, UID1)
    assert len(svc2.auto_trips()) == 1


def test_api_corrections():
    svc, m = make_service(), Monitor()
    auto_clear(svc, UID1, UID2)
    api = Api(svc, TOKEN, "/web/static", monitor=m)
    assert api.handle("GET", "/api/corrections", {}, b"").status == 401
    trips = json.loads(api.handle("GET", "/api/corrections", ADMIN, b"").body)["trips"]
    assert len(trips) == 2
    tid = [t for t in trips if t["passenger_id"] == "P002"][0]["trip_id"]
    body = json.dumps({"trip_id": tid, "stop_index": 1}).encode()
    resp = api.handle("POST", "/api/corrections", ADMIN, body)
    data = json.loads(resp.body)
    assert resp.status == 200 and data["refund"] == 24 - 12
    assert m.alerts[-1]["kind"] == "REFUNDED"
    assert api.handle("POST", "/api/corrections", ADMIN, body).status == 409
    assert api.handle("POST", "/api/corrections", ADMIN, b"{x").status == 400

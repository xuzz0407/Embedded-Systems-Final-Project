# 網頁推站（POST /api/station/advance）
import json

from web.api import Api
from core.monitor import Monitor
from helpers import make_service, advance_to, MemoryRepo, UID1

TOKEN = "secret-123"
ADMIN = {"x-admin-token": TOKEN}


def post(api, body=b""):
    resp = api.handle("POST", "/api/station/advance", ADMIN, body)
    return resp.status, json.loads(resp.body)


def test_requires_admin_and_post():
    api = Api(make_service(), TOKEN, "/web/static")
    assert api.handle("POST", "/api/station/advance", {}, b"").status == 401
    assert api.handle("GET", "/api/station/advance", ADMIN, b"").status == 405


def test_advance_same_as_button():
    svc = make_service()
    api = Api(svc, TOKEN, "/web/static")
    status, data = post(api)
    assert status == 200 and data["code"] == "ADVANCED" and data["stop"] == "B"
    assert svc.status()["current_stop_index"] == 1


def test_expect_guard_blocks_double_submit():
    svc = make_service()
    api = Api(svc, TOKEN, "/web/static")
    body = json.dumps({"expect_index": 0, "expect_run": 1}).encode()
    assert post(api, body)[0] == 200
    status, data = post(api, body)          # 同一個請求重送：不能再推一站
    assert status == 409 and data["code"] == "STALE_STATE" and data["current_stop_index"] == 1
    assert svc.status()["current_stop_index"] == 1


def test_terminal_clear_via_web_and_callback():
    svc = make_service()
    seen = []
    api = Api(svc, TOKEN, "/web/static", on_result=seen.append)
    svc.tap(UID1)
    advance_to(svc, 4)
    status, data = post(api, json.dumps({"expect_index": 4, "expect_run": 1}).encode())
    assert status == 200 and data["code"] == "NEW_RUN" and data["auto_alighted"] == 1
    assert seen and seen[0]["code"] == "NEW_RUN"
    assert svc.stats()["od_auto"][0][4] == 1


def test_monitor_used_when_no_callback():
    svc, m = make_service(), Monitor()
    api = Api(svc, TOKEN, "/web/static", monitor=m)
    svc.tap(UID1)
    advance_to(svc, 4)
    post(api)
    assert m.alerts[-1]["kind"] == "AUTO_ALIGHT"


def test_invalid_json_and_save_failure():
    repo = MemoryRepo()
    svc = make_service(repo)
    api = Api(svc, TOKEN, "/web/static")
    assert post(api, b"{bad")[0] == 400
    repo.fail = True
    status, data = post(api)
    assert status == 500 and data["code"] == "SAVE_FAILED"
    assert svc.status()["current_stop_index"] == 0

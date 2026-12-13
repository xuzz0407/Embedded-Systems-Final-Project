# F6 API（T09、T10、T11 的 HTTP 層）
import json

from web.api import Api
from web.server import parse_request_line, parse_header_line, build_head, HttpError
from helpers import make_service, raises, UID1

TOKEN = "secret-123"


def make_api(token=TOKEN):
    return Api(make_service(), token, "/web/static", 20, 50)


def call(api, method, target, body=b"", headers=None):
    resp = api.handle(method, target, headers or {}, body)
    data = json.loads(resp.body) if resp.body else None
    return resp, data


def test_status():
    resp, data = call(make_api(), "GET", "/api/status")
    assert resp.status == 200
    assert data["current_stop"] == "A" and data["on_board_count"] == 0


ADMIN = {"x-admin-token": TOKEN}


def test_passengers():
    _, data = call(make_api(), "GET", "/api/passengers", headers=ADMIN)
    assert [p["id"] for p in data["passengers"]] == ["P001", "P002", "P003"]


def test_admin_endpoints_require_token():
    api = make_api()
    for path in ("/api/passengers", "/api/transactions"):
        assert call(api, "GET", path)[0].status == 401
        assert call(api, "GET", path, headers={"x-admin-token": "wrong"})[0].status == 401
    assert call(make_api(token=""), "GET", "/api/passengers", headers={"x-admin-token": ""})[0].status == 403


def test_admin_token_case_insensitive():
    api = make_api(token="NtutCsie")
    for given in ("ntutcsie", "NTUTCSIE", "NtutCsie"):
        assert call(api, "GET", "/api/passengers", headers={"x-admin-token": given})[0].status == 200
    assert call(api, "GET", "/api/passengers", headers={"x-admin-token": "ntutcsi"})[0].status == 401


def test_card_lookup_public():
    api = make_api()
    api.service.tap(UID1)                 # UID1 = 04A1B2C3，末 4 碼 B2C3
    api.service.topup("P002", 5, "other")
    resp, data = call(api, "GET", "/api/card?last4=b2c3")   # 不分大小寫
    assert resp.status == 200
    assert data["passenger"]["id"] == "P001" and data["passenger"]["state"] == "ON_BUS"
    assert "uid" not in data["passenger"]
    assert [t["passenger_id"] for t in data["transactions"]] == ["P001"]  # 只看得到自己的交易
    # 末 4 碼不對、長度不對或沒給都查不到
    for q in ("last4=0000", "last4=B2C", "last4=B2C3F", "id=P001", ""):
        resp, data = call(api, "GET", "/api/card?" + q)
        assert resp.status == 404 and data["code"] == "UNKNOWN_CARD"


def test_card_lookup_ambiguous_last4():
    api = make_api()
    p = api.service.state["passengers"]
    p["P002"]["uid"] = p["P002"]["uid"][:-4] + p["P001"]["uid"][-4:]   # 兩張卡末 4 碼相同
    resp, data = call(api, "GET", "/api/card?last4=" + p["P001"]["uid"][-4:])
    assert resp.status == 404 and data["code"] == "UNKNOWN_CARD"


def test_fares_public():
    resp, data = call(make_api(), "GET", "/api/fares")
    assert resp.status == 200 and data["stops"] == ["A", "B", "C", "D", "E"]
    assert data["fare_table"]["regular"]["first_segment"] == 15


def test_transactions_limit():
    api = make_api()
    for i in range(5):
        api.service.topup("P001", 1, "r%d" % i)
    _, data = call(api, "GET", "/api/transactions?limit=2", headers=ADMIN)
    assert len(data["transactions"]) == 2
    _, data = call(api, "GET", "/api/transactions?limit=999", headers=ADMIN)
    assert len(data["transactions"]) == 5
    resp, _ = call(api, "GET", "/api/transactions?limit=-1", headers=ADMIN)
    assert resp.status == 400


def topup_body(pid="P001", amount=100, rid="demo-topup-001"):
    return json.dumps({"passenger_id": pid, "amount": amount, "request_id": rid}).encode()


def test_t09_topup_ok():
    api = make_api()
    resp, data = call(api, "POST", "/api/topup", topup_body(), {"x-admin-token": TOKEN})
    assert resp.status == 200 and data["ok"] and data["balance"] == 200


def test_t11_topup_retry_once():
    api = make_api()
    h = {"x-admin-token": TOKEN}
    call(api, "POST", "/api/topup", topup_body(), h)
    resp, data = call(api, "POST", "/api/topup", topup_body(), h)
    assert resp.status == 200 and data["duplicate"] and data["balance"] == 200
    assert api.service.passengers()[0]["balance"] == 200


def test_topup_requires_token():
    api = make_api()
    resp, data = call(api, "POST", "/api/topup", topup_body())
    assert resp.status == 401
    resp, data = call(api, "POST", "/api/topup", topup_body(), {"x-admin-token": "wrong"})
    assert resp.status == 401
    assert api.service.passengers()[0]["balance"] == 100


def test_topup_disabled_without_token_config():
    api = make_api(token="")
    resp, data = call(api, "POST", "/api/topup", topup_body(), {"x-admin-token": ""})
    assert resp.status == 403 and data["code"] == "ADMIN_TOKEN_NOT_SET"


def test_t10_bad_topups():
    api = make_api()
    h = {"x-admin-token": TOKEN}
    resp, data = call(api, "POST", "/api/topup", b"not json", h)
    assert resp.status == 400 and data["code"] == "INVALID_JSON"
    resp, data = call(api, "POST", "/api/topup", topup_body(amount=-1), h)
    assert resp.status == 400 and data["code"] == "INVALID_AMOUNT"
    resp, data = call(api, "POST", "/api/topup", topup_body(amount=1.5, rid="b"), h)
    assert resp.status == 400
    resp, data = call(api, "POST", "/api/topup", topup_body(pid="P404", rid="c"), h)
    assert resp.status == 404
    call(api, "POST", "/api/topup", topup_body(rid="d"), h)
    resp, data = call(api, "POST", "/api/topup", topup_body(amount=5, rid="d"), h)
    assert resp.status == 409


def test_method_and_404():
    api = make_api()
    assert call(api, "POST", "/api/status")[0].status == 405
    assert call(api, "GET", "/api/topup")[0].status == 405
    assert call(api, "GET", "/nope")[0].status == 404


def test_static_files_whitelisted():
    api = make_api()
    resp = api.handle("GET", "/", {}, b"")
    assert resp.file_path == "/web/static/index.html"
    assert api.handle("GET", "/admin", {}, b"").file_path == "/web/static/admin.html"
    assert api.handle("GET", "/../secrets.py", {}, b"").status == 404


def test_parse_request_line():
    assert parse_request_line("GET /api/status HTTP/1.1\r\n") == ("GET", "/api/status")
    raises(HttpError, parse_request_line, "garbage\r\n")
    raises(HttpError, parse_request_line, "GET http://x HTTP/1.1\r\n")


def test_parse_header_line():
    assert parse_header_line("X-Admin-Token: abc\r\n") == ("x-admin-token", "abc")
    raises(HttpError, parse_header_line, "bad header\r\n")


def test_build_head():
    h = build_head(200, "application/json", 10)
    assert h.startswith("HTTP/1.1 200 OK\r\n") and "Content-Length: 10" in h and h.endswith("\r\n\r\n")

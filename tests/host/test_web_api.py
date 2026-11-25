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


def test_passengers():
    _, data = call(make_api(), "GET", "/api/passengers")
    assert [p["id"] for p in data["passengers"]] == ["P001", "P002", "P003"]


def test_transactions_limit():
    api = make_api()
    for i in range(5):
        api.service.topup("P001", 1, "r%d" % i)
    _, data = call(api, "GET", "/api/transactions?limit=2")
    assert len(data["transactions"]) == 2
    _, data = call(api, "GET", "/api/transactions?limit=999")
    assert len(data["transactions"]) == 5
    resp, _ = call(api, "GET", "/api/transactions?limit=-1")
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

# HTTP API 路由與處理（F6）。
# 這個模組不碰 socket，也不 import machine/network，可在電腦端測試。
# 傳輸層（asyncio socket）在 web/server.py。

import json

# 乘客頁（/）與管理頁（/admin）共用 style.css、common.js。
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/admin": ("admin.html", "text/html; charset=utf-8"),
    "/admin.html": ("admin.html", "text/html; charset=utf-8"),
    "/common.js": ("common.js", "application/javascript; charset=utf-8"),
    "/rider.js": ("rider.js", "application/javascript; charset=utf-8"),
    "/admin.js": ("admin.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}

CARD_TX_LIMIT = 10

JSON_TYPE = "application/json"

# 失敗結果代碼對應的 HTTP 狀態碼
_ERROR_STATUS = {
    "UNKNOWN_PASSENGER": 404,
    "REQUEST_ID_CONFLICT": 409,
    "SAVE_FAILED": 500,
    "STALE_STATE": 409,
    "ENROLL_DUPLICATE": 409,
    "PASSENGER_LIMIT": 409,
    "NO_RECENT_UNKNOWN": 404,
    "TRIP_NOT_FOUND": 404,
    "ALREADY_CORRECTED": 409,
}


class Response:
    def __init__(self, status, content_type, body=None, file_path=None):
        self.status = status
        self.content_type = content_type
        self.body = body          # str，或 None
        self.file_path = file_path  # 靜態檔案路徑（分段送出），或 None


def _json(status, obj):
    return Response(status, JSON_TYPE, json.dumps(obj))


def _error(status, code, message=None):
    obj = {"ok": False, "code": code}
    if message:
        obj["message"] = message
    return _json(status, obj)


def parse_query(qs):
    out = {}
    if not qs:
        return out
    for part in qs.split("&"):
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
        else:
            k, v = part, ""
        out[k] = v
    return out


class Api:
    def __init__(self, service, admin_token, static_dir, tx_default=20, tx_max=50,
                 monitor=None, clock=None, on_result=None, autopilot=None, enroll=None):
        """monitor：core.monitor.Monitor 或 None；clock：回傳毫秒的函式（time.ticks_ms）。
        on_result：網頁推站後呼叫，讓 OLED、LED、蜂鳴器與異常提醒和實體按鈕一致（main.App.on_result）。"""
        self.service = service
        self.on_result = on_result
        self.autopilot = autopilot  # core.autopilot.AutoPilot 或 None
        self.enroll = enroll        # core.enroll.Enrollment 或 None
        self.monitor = monitor
        self.clock = clock or (lambda: 0)
        self.admin_token = admin_token or ""
        self.static_dir = static_dir.rstrip("/")
        self.tx_default = tx_default
        self.tx_max = tx_max

    def handle(self, method, target, headers, body):
        """method：'GET' 等；target：含查詢字串的路徑；headers：小寫鍵 dict；body：bytes。"""
        if "?" in target:
            path, qs = target.split("?", 1)
        else:
            path, qs = target, ""
        query = parse_query(qs)

        if path in STATIC_FILES:
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            name, ctype = STATIC_FILES[path]
            return Response(200, ctype, file_path=self.static_dir + "/" + name)

        if path == "/api/status":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            st = self.service.status()
            st["forecast_next"] = self.service.forecast_next()  # 下一站上下車預測（統計預測停站）
            if self.autopilot is not None:
                st["auto"] = self.autopilot.view(self.clock(), len(st["stops"]))
            if self.enroll is not None:
                st["enroll"] = self.enroll.view(self.clock())
            return _json(200, st)

        # --- 公開（乘客頁） ---
        if path == "/api/fares":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            return _json(200, self.service.fares())

        if path == "/api/card":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            info = self.service.card(query.get("last4", ""), CARD_TX_LIMIT)
            if info is None:
                return _error(404, "UNKNOWN_CARD")
            return _json(200, info)

        # --- 管理端（需 X-Admin-Token） ---
        if path == "/api/passengers":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            return _json(200, {"passengers": self.service.passengers()})

        if path == "/api/transactions":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            limit = self.tx_default
            raw = query.get("limit")
            if raw is not None:
                if not raw.isdigit():
                    return _error(400, "INVALID_LIMIT")
                limit = int(raw)
            if limit > self.tx_max:
                limit = self.tx_max
            return _json(200, {"transactions": self.service.transactions(limit)})

        if path == "/api/stats":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            return _json(200, self.service.stats())

        if path == "/api/stats/reset":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            result = self.service.reset_stats()
            return _json(200 if result["ok"] else _ERROR_STATUS.get(result["code"], 400), result)

        if path == "/api/alerts":
            if method != "GET":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            if self.monitor is None:
                return _json(200, {"counts": {}, "alerts": [], "total": 0})
            return _json(200, self.monitor.view(self.clock()))

        if path == "/api/alerts/clear":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            if self.monitor is not None:
                self.monitor.clear()
            return _json(200, {"ok": True, "code": "ALERTS_CLEARED"})

        if path == "/api/corrections":
            denied = self._check_admin(headers)
            if denied:
                return denied
            if method == "GET":
                return _json(200, {"trips": self.service.auto_trips()})
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            try:
                if isinstance(body, (bytes, bytearray)):
                    body = body.decode()
                data = json.loads(body)
            except Exception:
                return _error(400, "INVALID_JSON")
            if not isinstance(data, dict):
                return _error(400, "INVALID_JSON")
            result = self.service.correct_trip(data.get("trip_id"), data.get("stop_index"))
            if self.monitor is not None:
                self.monitor.record(result, self.clock())
            return _json(200 if result["ok"] else _ERROR_STATUS.get(result["code"], 400), result)

        if path == "/api/enroll":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            return self._enroll(body)

        if path == "/api/enroll/cancel":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            if self.enroll is not None:
                self.enroll.cancel()
            return _json(200, {"ok": True, "code": "ENROLL_CANCELLED"})

        if path == "/api/auto":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            return self._auto(body)

        if path == "/api/station/advance":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            denied = self._check_admin(headers)
            if denied:
                return denied
            return self._advance(body)

        if path == "/api/topup":
            if method != "POST":
                return _error(405, "METHOD_NOT_ALLOWED")
            return self._topup(headers, body)

        return _error(404, "NOT_FOUND")

    def _check_admin(self, headers):
        """管理端存取限制（Q10，2026-12-13 定案）：共用管理密碼，以 X-Admin-Token 標頭送出。
        比對不分大小寫（使用者要求）。通過回傳 None，否則回傳錯誤 Response。"""
        if not self.admin_token:
            return _error(403, "ADMIN_TOKEN_NOT_SET", "secrets.py 未設定 ADMIN_TOKEN，管理功能停用")
        if headers.get("x-admin-token", "").lower() != self.admin_token.lower():
            return _error(401, "UNAUTHORIZED")
        return None

    def _enroll(self, body):
        """開始註冊模式：{"type": "regular"|"student", "balance": 100}。
        加上 "use_last_unknown": true 則直接註冊 60 秒內最近刷過的未登錄卡。"""
        if self.enroll is None:
            return _error(404, "ENROLL_NOT_AVAILABLE")
        try:
            if isinstance(body, (bytes, bytearray)):
                body = body.decode()
            data = json.loads(body)
        except Exception:
            return _error(400, "INVALID_JSON")
        if not isinstance(data, dict):
            return _error(400, "INVALID_JSON")
        ptype, balance = data.get("type"), data.get("balance")
        err = self.service.check_enroll_params(ptype, balance)
        if err:
            return _error(400, err)
        now = self.clock()
        if data.get("use_last_unknown"):
            uid = self.enroll.last_unknown(now)
            if uid is None:
                return _error(404, "NO_RECENT_UNKNOWN", "沒有 60 秒內刷過的未登錄卡，請改用感應註冊")
            result = self.service.enroll(uid, ptype, balance)
            self.enroll.last_result = result
            if result["ok"]:
                self.enroll.forget_unknown()
            if self.on_result is not None:
                try:
                    self.on_result(result)
                except Exception:
                    pass
            return _json(200 if result["ok"] else _ERROR_STATUS.get(result["code"], 400), result)
        self.enroll.start(ptype, balance, now)
        r = self.enroll.view(now)
        r["ok"] = True
        r["code"] = "ENROLL_STARTED"
        return _json(200, r)

    def _auto(self, body):
        """切換自動／手動、暫停／繼續：{"mode": "auto"|"manual"} 或 {"paused": true|false}。"""
        if self.autopilot is None:
            return _error(404, "AUTO_NOT_AVAILABLE")
        try:
            if isinstance(body, (bytes, bytearray)):
                body = body.decode()
            data = json.loads(body)
        except Exception:
            return _error(400, "INVALID_JSON")
        if not isinstance(data, dict):
            return _error(400, "INVALID_JSON")
        now = self.clock()
        if "mode" in data:
            if data["mode"] not in ("auto", "manual"):
                return _error(400, "INVALID_MODE")
            self.autopilot.set_mode(data["mode"], now)
        if "paused" in data:
            self.autopilot.set_paused(bool(data["paused"]), now)
        r = self.autopilot.view(now)
        r["ok"] = True
        r["code"] = "AUTO_UPDATED"
        return _json(200, r)

    def _advance(self, body):
        """網頁推站：和實體按鈕呼叫同一個 advance_stop()（終點時＝終點清車）。
        可帶 {"expect_index": n, "expect_run": r}：目前站點或趟次不同就拒絕（409），
        避免網路重送或連按造成多推一站。"""
        data = {}
        if body:
            try:
                if isinstance(body, (bytes, bytearray)):
                    body = body.decode()
                data = json.loads(body) if body.strip() else {}
            except Exception:
                return _error(400, "INVALID_JSON")
            if not isinstance(data, dict):
                return _error(400, "INVALID_JSON")
        st = self.service.status()
        exp_i, exp_r = data.get("expect_index"), data.get("expect_run")
        if (exp_i is not None and exp_i != st["current_stop_index"]) or (exp_r is not None and exp_r != st["run_id"]):
            return _json(409, {"ok": False, "code": "STALE_STATE",
                               "current_stop_index": st["current_stop_index"], "run_id": st["run_id"]})
        result = self.service.advance_stop()
        if self.on_result is not None:
            try:
                self.on_result(result)
            except Exception:
                pass
        elif self.monitor is not None:
            self.monitor.record(result, self.clock())
        status = 200 if result["ok"] else _ERROR_STATUS.get(result["code"], 400)
        return _json(status, result)

    def _topup(self, headers, body):
        denied = self._check_admin(headers)
        if denied:
            return denied
        try:
            if isinstance(body, (bytes, bytearray)):
                body = body.decode()
            data = json.loads(body)
        except Exception:
            return _error(400, "INVALID_JSON")
        if not isinstance(data, dict):
            return _error(400, "INVALID_JSON")

        result = self.service.topup(data.get("passenger_id"), data.get("amount"), data.get("request_id"))
        if self.monitor is not None and result["code"] == "SAVE_FAILED":
            self.monitor.record(result, self.clock())
        if result["ok"]:
            return _json(200, result)
        return _json(_ERROR_STATUS.get(result["code"], 400), result)

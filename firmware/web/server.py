# 精簡 asyncio HTTP Server（F6）。
# Q11 暫定：自行以 asyncio.start_server 實作，不引入第三方框架。
#
# 限制（規格 4.6 節）：請求大小上限、讀取逾時、同時連線數上限；
# 靜態檔分段讀取送出，避免一次配置大塊記憶體。
# 尚未在 Pico 2 W 實機測試。

try:
    import asyncio
except ImportError:  # 舊版 MicroPython
    import uasyncio as asyncio

_REASONS = {
    200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
    404: "Not Found", 405: "Method Not Allowed", 408: "Request Timeout",
    409: "Conflict", 413: "Payload Too Large", 500: "Internal Server Error",
    503: "Service Unavailable",
}

CHUNK = 512


class HttpError(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


def parse_request_line(line):
    """'GET /api/status HTTP/1.1' -> ('GET', '/api/status')"""
    parts = line.strip().split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/"):
        raise HttpError(400)
    method, target = parts[0].upper(), parts[1]
    if not target.startswith("/"):
        raise HttpError(400)
    return method, target


def parse_header_line(line):
    if ":" not in line:
        raise HttpError(400)
    k, v = line.split(":", 1)
    return k.strip().lower(), v.strip()


def build_head(status, content_type, length=None):
    head = "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nConnection: close\r\nCache-Control: no-store\r\n" % (
        status, _REASONS.get(status, "OK"), content_type)
    if length is not None:
        head += "Content-Length: %d\r\n" % length
    return head + "\r\n"


class HttpServer:
    def __init__(self, api, port=80, max_request_bytes=2048, read_timeout_ms=3000, max_connections=3):
        self.api = api
        self.port = port
        self.max_request_bytes = max_request_bytes
        self.timeout_s = read_timeout_ms / 1000
        self.max_connections = max_connections
        self.active = 0
        self.server = None

    async def start(self):
        self.server = await asyncio.start_server(self._handle, "0.0.0.0", self.port)
        return self.server

    async def _read_request(self, reader):
        """讀取整個請求，總量不超過 max_request_bytes。
        不用 readline()：它會一直讀到換行，惡意或異常的長行可能耗盡記憶體。
        整段讀取的逾時由呼叫端的 wait_for 控制。
        """
        limit = self.max_request_bytes
        buf = b""
        while True:
            end = buf.find(b"\r\n\r\n")
            if end >= 0:
                break
            if len(buf) >= limit:
                raise HttpError(413)
            chunk = await reader.read(min(256, limit - len(buf)))
            if not chunk:
                raise HttpError(400)  # 標頭尚未結束連線就關閉
            buf += chunk

        try:
            head = buf[:end].decode()
        except Exception:
            raise HttpError(400)
        lines = head.split("\r\n")
        method, target = parse_request_line(lines[0])
        headers = {}
        for line in lines[1:]:
            if line:
                k, v = parse_header_line(line)
                headers[k] = v

        n = 0
        length = headers.get("content-length")
        if length is not None:
            if not length.isdigit():
                raise HttpError(400)
            n = int(length)
        if end + 4 + n > limit:
            raise HttpError(413)
        body = buf[end + 4:]
        while len(body) < n:
            chunk = await reader.read(n - len(body))
            if not chunk:
                raise HttpError(400)
            body += chunk
        return method, target, headers, body[:n]

    async def _send_simple(self, writer, status, text):
        body = '{"ok": false, "code": "HTTP_%d"}' % status
        writer.write(build_head(status, "application/json", len(body)).encode() + body.encode())
        await writer.drain()

    async def _send(self, writer, resp):
        if resp.file_path is None:
            data = resp.body.encode()
            writer.write(build_head(resp.status, resp.content_type, len(data)).encode())
            writer.write(data)
            await writer.drain()
            return
        try:
            f = open(resp.file_path, "rb")
        except OSError:
            await self._send_simple(writer, 404, "")
            return
        try:
            writer.write(build_head(resp.status, resp.content_type).encode())
            await writer.drain()
            while True:
                chunk = f.read(CHUNK)
                if not chunk:
                    break
                writer.write(chunk)
                await writer.drain()
        finally:
            f.close()

    async def _handle(self, reader, writer):
        if self.active >= self.max_connections:
            try:
                await self._send_simple(writer, 503, "")
            finally:
                await self._close(writer)
            return
        self.active += 1
        try:
            try:
                method, target, headers, body = await asyncio.wait_for(
                    self._read_request(reader), self.timeout_s)
                resp = self.api.handle(method, target, headers, body)
                await self._send(writer, resp)
            except HttpError as e:
                await self._send_simple(writer, e.status, "")
            except asyncio.TimeoutError:
                await self._send_simple(writer, 408, "")
            except Exception as e:  # 單一連線出錯不影響主迴圈
                print("http error:", e)
                try:
                    await self._send_simple(writer, 500, "")
                except Exception:
                    pass
        finally:
            self.active -= 1
            await self._close(writer)

    async def _close(self, writer):
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass

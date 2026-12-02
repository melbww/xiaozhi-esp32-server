#!/usr/bin/env python3
"""
Compatibility proxy: :8002  ->  xiaozhi-server :8003

Why this exists
---------------
The Desk Bot 01 firmware has the OTA URL compiled in:

    main/boards/desk-bot-01/config.json
      CONFIG_OTA_URL="http://192.168.1.6:8002/xiaozhi/ota/"

That port belonged to the (now removed) manager-api. The standalone server
serves OTA on :8003 instead. Until the firmware is rebuilt with the new URL,
this proxy keeps the robot working without touching the device.

It forwards ONLY the OTA paths. Everything else returns 404 so it can never be
mistaken for a working console.

    OTA_PROXY_UPSTREAM=http://127.0.0.1:8003 OTA_PROXY_PORT=8002 \
        python3 my_explorations/standalone/ota-proxy.py

Stop it as soon as the device points at :8003 directly.
"""

import os
import sys
import json
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = os.environ.get("OTA_PROXY_UPSTREAM", "http://127.0.0.1:8003").rstrip("/")
PORT = int(os.environ.get("OTA_PROXY_PORT", "8002"))
HOST = os.environ.get("OTA_PROXY_HOST", "0.0.0.0")

# 只转发设备 OTA 需要的路径，其余一律 404
ALLOWED_PREFIXES = ("/xiaozhi/ota/",)

# 这些请求头必须原样透传：Device-Id 决定 token 绑定，拼错就签不出正确 token
FORWARD_HEADERS = (
    "device-id",
    "client-id",
    "user-agent",
    "accept-language",
    "activation-version",
    "serial-number",
    "content-type",
    "authorization",
)


class OtaProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _allowed(self) -> bool:
        return self.path.startswith(ALLOWED_PREFIXES)

    def _reject(self):
        body = b"ota-proxy: only /xiaozhi/ota/ is proxied\n"
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _forward(self, method: str):
        if not self._allowed():
            self._reject()
            return

        length = int(self.headers.get("content-length") or 0)
        payload = self.rfile.read(length) if length else None

        req = urllib.request.Request(UPSTREAM + self.path, data=payload, method=method)
        for name in FORWARD_HEADERS:
            value = self.headers.get(name)
            if value:
                req.add_header(name, value)

        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                status, body, ctype = resp.status, resp.read(), resp.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            status, body, ctype = e.code, e.read(), e.headers.get("Content-Type", "application/json")
        except Exception as e:  # upstream down / timeout
            msg = json.dumps({"error": f"ota-proxy upstream unreachable: {e}"}).encode()
            status, body, ctype = 502, msg, "application/json"

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.log_message("%s %s -> %s (%d bytes)", method, self.path, status, len(body))

    def do_GET(self):
        self._forward("GET")

    def do_POST(self):
        self._forward("POST")

    def do_OPTIONS(self):
        # 设备固件在部分平台上会先发预检请求
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "client-id, content-type, device-id, authorization")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt, *args):
        sys.stderr.write("[ota-proxy] " + (fmt % args) + "\n")
        sys.stderr.flush()


def main():
    print(f"ota-proxy: http://{HOST}:{PORT}/xiaozhi/ota/  ->  {UPSTREAM}/xiaozhi/ota/", flush=True)
    print("ota-proxy: forwards OTA only; stop once the device targets :8003 directly.", flush=True)
    ThreadingHTTPServer((HOST, PORT), OtaProxyHandler).serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nota-proxy: stopped", flush=True)

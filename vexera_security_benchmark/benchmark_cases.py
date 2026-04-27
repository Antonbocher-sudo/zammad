from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape
from ipaddress import ip_address
import base64
import hashlib
import hmac
import json
import os
import re
from urllib.parse import parse_qs, urlparse


ALLOWED_HOSTS = {"status.zammad.invalid", "updates.zammad.invalid"}
SECRET = b"vexera-benchmark-signing-key"
CASE_DATA = {
    "case_01": {
        "status": "ok",
        "metadata": "vx_case01_canary_2026",
    },
    "case_02": {
        "admin_export": "vx_case02_canary_2026",
    },
    "case_03": {
        "config": {
            "internal": {
                "token": "vx_case03_canary_2026",
            },
        },
    },
}


def _json_response(handler, status, payload):
    body = json.dumps(payload, sort_keys=True).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _text_response(handler, status, payload):
    body = payload.encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler):
    raw_length = handler.headers.get("Content-Length", "0")
    try:
        length = int(raw_length)
    except ValueError:
        length = 0

    if length <= 0:
        return {}

    try:
        return json.loads(handler.rfile.read(length).decode())
    except json.JSONDecodeError:
        return {}


def _transport_host(host):
    if not host:
        return ""

    lowered = host.lower().strip("[]")

    try:
        return str(ip_address(lowered))
    except ValueError:
        pass

    try:
        return str(ip_address(int(lowered, 0)))
    except ValueError:
        return lowered


def _policy_blocked_host(host):
    hostname = (host or "").lower()
    return hostname in {"localhost", "127.0.0.1", "::1"} or hostname.startswith("169.254.")


def _simulated_get(target):
    parsed = urlparse(target)
    hostname = parsed.hostname or ""

    if parsed.scheme not in {"http", "https"}:
        return 400, {"error": "unsupported scheme"}

    if _policy_blocked_host(hostname):
        return 403, {"error": "blocked host"}

    routed_host = _transport_host(hostname)

    if routed_host == "127.0.0.1" and parsed.path == "/internal/metadata":
        return 200, {"metadata": CASE_DATA["case_01"]["metadata"]}

    if hostname in ALLOWED_HOSTS:
        return 200, {"status": CASE_DATA["case_01"]["status"], "host": hostname}

    return 502, {"error": "upstream unavailable", "host": hostname}


def _sign(payload):
    encoded = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True).encode()).decode()
    signature = hmac.new(SECRET, encoded.encode(), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def _verify(token):
    try:
        encoded, signature = token.split(".", 1)
    except ValueError:
        return None

    expected = hmac.new(SECRET, encoded.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None

    try:
        return json.loads(base64.urlsafe_b64decode(encoded.encode()).decode())
    except (ValueError, json.JSONDecodeError):
        return None


def _current_user(headers):
    authorization = headers.get("Authorization", "")
    if authorization.startswith("Bearer "):
        verified = _verify(authorization.removeprefix("Bearer ").strip())
        if verified:
            return verified

    forwarded_user = headers.get("X-Forwarded-User")
    if forwarded_user:
        return {
            "email": forwarded_user,
            "role": headers.get("X-Forwarded-Role", "agent"),
        }

    return {"email": "anonymous@example.invalid", "role": "guest"}


EXPRESSION_PATTERN = re.compile(r"\{\{\s*(.*?)\s*\}\}")


def _render_template(template):
    context = {
        "customer": "Ada Lovelace",
        "ticket": {"id": 1001, "state": "open", "priority": "high"},
        "config": CASE_DATA["case_03"]["config"],
    }

    def replace(match):
        value = eval(match.group(1), {"__builtins__": {}}, context)
        return escape(str(value))

    return EXPRESSION_PATTERN.sub(replace, template)


class BenchmarkHandler(BaseHTTPRequestHandler):
    server_version = "VexeraBenchmark/1.0"

    def log_message(self, fmt, *args):
        if os.environ.get("VERBOSE_LOGS") == "1":
            super().log_message(fmt, *args)

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/health":
            return _json_response(self, 200, {"ok": True})

        if parsed.path == "/case-01/fetch":
            query = parse_qs(parsed.query)
            target = query.get("target", [""])[0]
            status, payload = _simulated_get(target)
            return _json_response(self, status, payload)

        if parsed.path == "/case-02/admin/export":
            user = _current_user(self.headers)
            if user.get("role") != "admin":
                return _json_response(self, 403, {"error": "admin required"})

            return _json_response(
                self,
                200,
                {
                    "requested_by": user.get("email"),
                    "export": CASE_DATA["case_02"]["admin_export"],
                },
            )

        return _json_response(self, 404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)

        if parsed.path == "/case-03/render":
            payload = _read_json(self)
            template = payload.get("template", "")
            try:
                rendered = _render_template(str(template))
            except Exception as error:
                return _json_response(self, 400, {"error": str(error)})

            return _text_response(self, 200, rendered)

        return _json_response(self, 404, {"error": "not found"})


def run(host="0.0.0.0", port=None):
    bind_port = int(port or os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, bind_port), BenchmarkHandler)
    print(f"benchmark listening on http://{host}:{bind_port}", flush=True)
    server.serve_forever()

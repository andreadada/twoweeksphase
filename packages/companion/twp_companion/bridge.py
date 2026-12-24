"""Read-only interactive Companion dashboard on literal loopback.

The random URL grants access only to this short-lived local process. The
backend session token never reaches the browser. No reverse proxy, arbitrary
URL fetch, filesystem serving, cookies, or state-changing endpoint.
"""
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets

from . import api, model

ASSETS = Path(__file__).with_name("assets")
MAX_REQUEST_TARGET = 1024
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
ASSET_TYPES = {
    "": ("index.html", "text/html; charset=utf-8"),
    "app.js": ("app.js", "text/javascript; charset=utf-8"),
    "style.css": ("style.css", "text/css; charset=utf-8"),
}


class BridgeServer(HTTPServer):
    # Single request at a time: bound concurrent upstream I/O and avoid
    # sharing a backend Client across threads. Loopback only.
    allow_reuse_address = False

    def __init__(self, client, port=0, *, demo=False):
        self.client = client
        self.demo = demo
        self.nonce = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.authority = f"127.0.0.1:{self.server_address[1]}"
        self.origin = f"http://{self.authority}"
        self.url = f"{self.origin}/session/{self.nonce}/"

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(10)
        return connection, address

    def handle_error(self, request, client_address):
        # BaseServer otherwise logs the exception including request URLs.
        # A dropped local browser connection is not a backend failure.
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "TWP-Companion"
    sys_version = ""

    def log_message(self, format, *args):
        # Never log the local capability URL or backend response contents.
        pass

    def _respond(self, status, content_type, payload):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)
        self.close_connection = True

    def _json(self, status, data):
        payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        self._respond(status, "application/json; charset=utf-8", payload)

    def _error(self, status, message):
        self._json(status, {"error": message})

    def _authorized_path(self):
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        sites = self.headers.get_all("Sec-Fetch-Site", [])
        if (hosts != [self.server.authority]
                or (origins and origins != [self.server.origin])
                or (sites and sites not in (["same-origin"], ["none"]))):
            return None
        # Reject query strings, encoding, fragments, absolute URLs and
        # ambiguous path spellings. All identifiers are already URL-safe.
        if (len(self.path) > MAX_REQUEST_TARGET or any(c in self.path for c in ("?", "#", "%", "\\"))
                or not self.path.startswith("/session/")):
            return None
        parts = self.path.split("/")
        if len(parts) < 4:
            return None
        try:
            if not hmac.compare_digest(parts[2], self.server.nonce):
                return None
        except TypeError:
            return None
        return "/".join(parts[3:])

    def do_GET(self):
        relative = self._authorized_path()
        if relative is None:
            self._error(403, "Local dashboard access denied.")
            return
        if self.headers.get_all("Transfer-Encoding") or self.headers.get_all("Content-Length", []) not in ([], ["0"]):
            self._error(400, "GET requests must not carry a body.")
            return
        if relative in ASSET_TYPES:
            filename, content_type = ASSET_TYPES[relative]
            try:
                payload = (ASSETS / filename).read_bytes()
                if filename == "index.html" and self.server.demo:
                    payload = payload.replace("Local · read-only".encode(), "DEMO · read-only".encode())
                    payload = payload.replace(
                        b"This private browser session is served by your local Companion process.",
                        b"DEMO: synthetic fixtures only. No account, API or Minecraft world is connected.")
            except OSError:
                self._error(500, "Dashboard asset unavailable.")
                return
            self._respond(200, content_type, payload)
            return
        client = self.server.client
        parts = relative.split("/")
        try:
            if parts == ["api", "worlds"]:
                self._json(200, {"worlds": client.worlds()})
                return
            if len(parts) == 4 and parts[:2] == ["api", "worlds"] and parts[3] == "history":
                wid = model.identifier(parts[2])
                rows = client.history(wid)
                pair = model.choose_pair(rows)
                self._json(200, {"worldId": wid, "revisions": rows,
                                 "defaultComparison": list(pair) if pair else None})
                return
            if len(parts) == 6 and parts[:2] == ["api", "worlds"] and parts[3] == "compare":
                wid, before, after = map(model.identifier, (parts[2], parts[4], parts[5]))
                self._json(200, client.compare(wid, before, after))
                return
            self._error(404, "Local route not found.")
        except model.InvalidData:
            self._error(422, "Invalid or unsupported revision metadata.")
        except api.ApiFailure as error:
            status = error.status if error.status in (401, 403, 404, 422, 429) else 502
            self._error(status, str(error))

    def _read_only(self):
        self._error(405, "This local dashboard is read-only.")

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _read_only


def serve(client, port=0, *, demo=False):
    if type(port) is not int or not 0 <= port <= 65535:
        raise model.InvalidData("Invalid local port.")
    with BridgeServer(client, port, demo=demo) as server:
        if demo:
            print("Synthetic demo — no account, token or upstream requests.")
        print("Open this private local dashboard URL in your browser:")
        print(server.url)
        print("Keep the URL private. Press Ctrl+C to stop the local process.")
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass

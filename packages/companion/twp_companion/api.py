"""GET-only client. Tokens stay in memory and never enter reports or URLs."""
import ipaddress
from http.client import HTTPException
import json
import re
import ssl
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (HTTPRedirectHandler, HTTPSHandler, ProxyHandler,
                            Request, build_opener)

from . import model

MAX_BODY = 16 * 1024 * 1024
HOSTNAME = re.compile(r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


class ApiFailure(RuntimeError):
    """A safe, fixed error message with an optional HTTP status."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def origin(value):
    if (not isinstance(value, str) or not value or len(value) > 512
            or any(ord(c) <= 32 or ord(c) == 127 for c in value)
            or "@" in value or "\\" in value or "%" in value):
        raise model.InvalidData("Invalid API origin.")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        raise model.InvalidData("Invalid API origin.") from None
    if (parsed.scheme not in {"https", "http"} or not host or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment or "?" in value or "#" in value
            or parsed.username is not None or parsed.password is not None
            or (port is not None and not 1 <= port <= 65535)):
        raise model.InvalidData("Use an HTTPS origin without a path, query or credentials.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is None and not HOSTNAME.fullmatch(host):
        raise model.InvalidData("Invalid API host.")
    if parsed.scheme == "http" and (address is None or not address.is_loopback):
        raise model.InvalidData("Plain HTTP is allowed only for a literal loopback address.")
    normalized = f"[{host}]" if address and address.version == 6 else host
    expected = normalized + (f":{port}" if port is not None else "")
    if parsed.netloc.lower() != expected.lower():
        raise model.InvalidData("Invalid API authority.")
    return f"{parsed.scheme}://{expected}"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, base, token, *, opener=None, timeout=15):
        self.base = origin(base)
        if (not isinstance(token, str) or not 1 <= len(token) <= 8192
                or any(not 33 <= ord(c) <= 126 for c in token)):
            raise model.InvalidData("Invalid session token.")
        self._token = token
        self._timeout = timeout
        self._opener = opener or build_opener(
            ProxyHandler({}), NoRedirect(),
            HTTPSHandler(context=ssl.create_default_context()),
        )

    def _get(self, path):
        req = Request(self.base + path, method="GET", headers={
            "Authorization": "Bearer " + self._token,
            "Accept": "application/json",
            "Cache-Control": "no-store",
            "User-Agent": "TwoWeeksPhase-Companion-Preview/0.1",
            "X-SharedWorld-Version": "0.5.7",
        })
        try:
            with self._opener.open(req, timeout=self._timeout) as response:
                if response.status != 200:
                    raise ApiFailure("Unexpected API response.", response.status)
                if response.headers.get_content_type() != "application/json":
                    raise ApiFailure("API did not return JSON.")
                raw = response.read(MAX_BODY + 1)
        except HTTPError as error:
            status = error.code
            error.close()
            # Do not echo server bodies, Location headers, or request details.
            message = {
                401: "Session missing or expired.",
                403: "Access to this world is not permitted.",
                404: "World, revision or comparison endpoint not found.",
                422: "Revision comparison exceeds supported limits.",
                429: "Comparison busy; retry manually later.",
            }.get(status, "API request failed.")
            raise ApiFailure(message, status) from None
        except (URLError, TimeoutError, OSError, HTTPException):
            raise ApiFailure("Could not connect securely to the configured API.") from None
        if len(raw) > MAX_BODY:
            raise ApiFailure("API response exceeds the local size limit.")
        try:
            return json.loads(raw, object_pairs_hook=model.unique_json_fields)
        except (ValueError, RecursionError):
            raise ApiFailure("API returned invalid JSON.") from None

    def worlds(self):
        return model.worlds(self._get("/worlds"))

    def history(self, world_id):
        world_id = model.identifier(world_id)
        return model.history(self._get(f"/worlds/{world_id}/snapshots"))

    def compare(self, world_id, before, after):
        world_id, before, after = map(model.identifier, (world_id, before, after))
        value = self._get(f"/worlds/{world_id}/snapshots/compare/{before}/{after}")
        return model.comparison(value, world_id, before, after)

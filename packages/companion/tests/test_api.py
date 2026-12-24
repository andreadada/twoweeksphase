from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import unittest
from unittest.mock import patch

from twp_companion import api, demo, model
from common import snapshot_wire, world_wire


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Authorization")))
        status, content_type, payload, extra = self.server.routes.get(
            self.path, (404, "application/json", b'{"error":"private-body"}', {}))
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in extra.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)


@contextmanager
def fixture():
    with HTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
        server.requests = []
        server.routes = {}
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join(timeout=3)


def response(value):
    return 200, "application/json", json.dumps(value).encode(), {}


class ApiTests(unittest.TestCase):
    def test_origin_requires_https_except_literal_loopback(self):
        self.assertEqual(api.origin("https://example.test/"), "https://example.test")
        self.assertEqual(api.origin("http://127.0.0.1:8787"), "http://127.0.0.1:8787")
        self.assertEqual(api.origin("http://[::1]:8787"), "http://[::1]:8787")
        for bad in ("http://example.test", "http://localhost", "https://user@example.test",
                    "https://example.test/path", "https://example.test?x=1",
                    "https://example.test#x", "https://example.test:", "https://example.test:0",
                    "https://example.test\\@other.test", "https://exa mple.test", "file:///tmp/x",
                    "https://example.test\n", "https://example.test:65536"):
            with self.subTest(bad=bad), self.assertRaises(model.InvalidData):
                api.origin(bad)

    def test_get_only_sanitized_and_expected_routes(self):
        with fixture() as (server, base):
            _, _, comparison = demo.sample()
            server.routes["/worlds"] = response([world_wire()])
            server.routes["/worlds/demo-world/snapshots"] = response(snapshot_wire())
            server.routes["/worlds/demo-world/snapshots/compare/demo-41/demo-42"] = response(comparison)
            client = api.Client(base, "synthetic-token")
            self.assertNotIn("private-", str(client.worlds()))
            self.assertNotIn("private-", str(client.history("demo-world")))
            self.assertEqual(client.compare("demo-world", "demo-41", "demo-42")["totals"]["added"]["files"], 4)
            self.assertEqual(len(server.requests), 3)
            self.assertTrue(all(auth == "Bearer synthetic-token" for _, auth in server.requests))
            with self.assertRaises(model.InvalidData):
                client.history("../other")
            self.assertEqual(len(server.requests), 3)

    def test_redirect_is_not_followed_even_same_origin(self):
        with fixture() as (server, base):
            server.routes["/worlds"] = (302, "text/plain", b"", {"Location": base + "/capture"})
            server.routes["/capture"] = response([])
            client = api.Client(base, "synthetic-token")
            with self.assertRaises(api.ApiFailure) as error:
                client.worlds()
            self.assertEqual(error.exception.status, 302)
            self.assertEqual([p for p, _ in server.requests], ["/worlds"])

    def test_errors_do_not_echo_remote_body(self):
        with fixture() as (server, base):
            for status in (401, 403, 404, 422, 429, 500):
                server.routes["/worlds"] = status, "application/json", b'{"secret":"never-echo"}', {}
                with self.subTest(status=status), self.assertRaises(api.ApiFailure) as error:
                    api.Client(base, "synthetic-token").worlds()
                self.assertEqual(error.exception.status, status)
                self.assertNotIn("never-echo", str(error.exception))

    def test_bad_content_type_duplicate_json_and_limits(self):
        with fixture() as (server, base):
            client = api.Client(base, "synthetic-token")
            for content_type, body in (("text/html", b"<html>not json</html>"),
                                       ("application/json", b"broken"),
                                       ("application/json", b'{"x":1,"x":2}')):
                server.routes["/worlds"] = 200, content_type, body, {}
                with self.assertRaises(api.ApiFailure):
                    client.worlds()
            server.routes["/worlds"] = 200, "application/json", b" " * 101, {}
            with patch.object(api, "MAX_BODY", 100), self.assertRaises(api.ApiFailure):
                client.worlds()

    def test_token_header_validation(self):
        for token in ("", "has space", "bad\r\nheader", "x" * 8193, "\u2603"):
            with self.subTest(token_length=len(token)), self.assertRaises(model.InvalidData):
                api.Client("https://example.test", token)


if __name__ == "__main__":
    unittest.main()

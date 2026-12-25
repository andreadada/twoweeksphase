from contextlib import contextmanager
from http.client import HTTPConnection
import json
import threading
import unittest
from urllib.parse import urlsplit

from twp_companion import api, bridge, demo


class FakeClient:
    def __init__(self):
        self.world, self.revisions, self.comparison = demo.sample()
        self.calls = []
        self.failure = None

    def worlds(self):
        self.calls.append(("worlds",))
        if self.failure:
            raise self.failure
        return [self.world]

    def history(self, world):
        self.calls.append(("history", world))
        return self.revisions

    def compare(self, world, before, after):
        self.calls.append(("compare", world, before, after))
        return self.comparison


@contextmanager
def fixture(client=None, *, demo_mode=False):
    client = client or FakeClient()
    with bridge.BridgeServer(client, demo=demo_mode) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        try:
            yield server, client
        finally:
            server.shutdown()
            worker.join(timeout=3)


def request(server, suffix="", *, method="GET", headers=None, raw=None):
    target = raw if raw is not None else urlsplit(server.url).path + suffix
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    try:
        conn.request(method, target, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


class BridgeTests(unittest.TestCase):
    def test_static_assets_and_no_remote_credentials(self):
        with fixture() as (server, client):
            status, headers, body = request(server)
            self.assertEqual(status, 200)
            self.assertIn(b"World changes", body)
            self.assertIn("no-store", headers["Cache-Control"])
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            self.assertEqual(headers["Referrer-Policy"], "no-referrer")
            self.assertEqual(request(server, "app.js")[0], 200)
            self.assertEqual(request(server, "style.css")[0], 200)
            self.assertEqual(client.calls, [])
            self.assertNotIn(server.nonce.encode(), body)

    def test_only_explicit_read_routes_and_validated_ids(self):
        with fixture() as (server, client):
            status, _, body = request(server, "api/worlds")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["worlds"][0]["id"], "demo-world")
            status, _, body = request(server, "api/worlds/demo-world/history")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["defaultComparison"], ["demo-41", "demo-42"])
            status, _, body = request(server, "api/worlds/demo-world/compare/demo-41/demo-42")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["totals"]["added"]["files"], 4)
            self.assertEqual(request(server, "api/worlds/bad.id/history")[0], 422)
            self.assertEqual(request(server, "api/anything-else")[0], 404)
            self.assertEqual(client.calls, [
                ("worlds",), ("history", "demo-world"),
                ("compare", "demo-world", "demo-41", "demo-42"),
            ])

    def test_wrong_host_cross_site_and_wrong_nonce_denied(self):
        with fixture() as (server, client):
            for headers in ({"Host": "evil.invalid"}, {"Origin": "https://evil.invalid"},
                            {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
                self.assertEqual(request(server, "api/worlds", headers=headers)[0], 403)
            self.assertEqual(request(server, raw="/session/wrong/api/worlds")[0], 403)
            self.assertEqual(request(server, "api/worlds?url=https://evil.invalid")[0], 403)
            self.assertEqual(request(server, "api/worlds/%2e%2e/history")[0], 403)
            self.assertEqual(request(server, "api/worlds", headers={"Content-Length": "1"})[0], 400)
            self.assertEqual(client.calls, [])

    def test_writes_are_not_forwarded(self):
        with fixture() as (server, client):
            for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"):
                self.assertEqual(request(server, "api/worlds", method=method)[0], 405)
            self.assertEqual(client.calls, [])

    def test_interactive_demo_is_explicit_and_needs_no_upstream(self):
        with fixture(demo.DemoClient(), demo_mode=True) as (server, _):
            status, _, body = request(server)
            self.assertEqual(status, 200)
            self.assertIn(b"DEMO: synthetic fixtures only", body)
            status, _, body = request(server, "api/worlds/demo-world/compare/demo-42/demo-41")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["totals"]["removed"]["files"], 4)
            self.assertEqual(request(server, "api/worlds/real-world/history")[0], 404)

    def test_safe_upstream_failure(self):
        with fixture() as (server, client):
            client.failure = api.ApiFailure("Access to this world is not permitted.", 403)
            status, _, body = request(server, "api/worlds")
            self.assertEqual(status, 403)
            self.assertEqual(json.loads(body)["error"], "Access to this world is not permitted.")


if __name__ == "__main__":
    unittest.main()

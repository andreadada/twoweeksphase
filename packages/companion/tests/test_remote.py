"""Synthetic server contract tests; no credentials or real Minecraft needed."""
import tempfile
from pathlib import Path
import unittest

from twp_companion import api, model, remote, revisions
from test_revisions import descriptor, policy_raw, working


class FakeServer(remote.PaperClient):
    def __init__(self):
        self.current = None
        self.objects = {}
        self.manifests = {}
        self.authority = {"runtimeEpoch": 1, "hostToken": "synthetic-token"}
        self.active = False
        self.corrupt = False
        self.bad_plan = False
        self.calls = []

    def _request(self, method, path, *, value=None, blob=None, authority=None, binary=False):
        self.calls.append((method, path))
        if path.endswith("/head"):
            return {"worldId": "world-fixture", "headManifest": self.current}
        if path.endswith("/lease"):
            self.active = True
            return {"action": "host", "assignment": self.authority}
        if path.endswith("/release"):
            self.active = False
            return {"graceful": True}
        if path.endswith("/progress"):
            return {}
        if path.endswith("/plan") or path.endswith("/publish"):
            assert self.active
            raw = value["manifestJson"]
            rev = revisions.Revision.parse(revisions.decode(raw))
            if path.endswith("/plan"):
                missing = [{"sha256": key, "size": size} for key,size in rev.objects().items()
                           if key not in self.objects]
                if self.bad_plan:
                    missing.append({"sha256": "0"*64, "size": 1})
                return {"manifestId": rev.manifest_id, "headManifest": self.current, "missing": missing}
            assert all(key in self.objects for key in rev.objects())
            self.current = rev.manifest_id
            self.manifests[self.current] = raw
            return {"manifestId": self.current}
        if "/objects/" in path:
            key = path.rsplit("/", 1)[1]
            if method == "PUT":
                assert self.active and authority == self.authority
                assert revisions.sha(blob) == key
                self.objects[key] = blob
                return {"sha256": key, "stored": True}
            data = self.objects[key]
            return b"x"*len(data) if self.corrupt else data
        mid = path.rsplit("/", 1)[1]
        return {"manifestId": mid, "manifestJson": self.manifests[mid]}


class RemoteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = working(self.root / "work")
        self.desc = descriptor()
        self.policy = revisions.Policy.parse(policy_raw(), self.desc)
        self.sender = revisions.Store(self.root / "sender", self.desc.world_id)
        self.receiver = revisions.Store(self.root / "receiver", self.desc.world_id)
        self.server = FakeServer()

    def capture(self, desc, parent):
        return self.sender.capture(self.work, desc, self.policy, parent,
                                   reviewed_offline=True)["manifestId"]

    def push(self, mid):
        return self.server.push(self.sender, mid, approved_policy=self.policy.digest, confirmed=True)

    def test_roundtrip_incremental_and_explicit_local_head(self):
        first = self.capture(self.desc, None)
        pushed = self.push(first)
        self.assertTrue(pushed["leaseReleaseConfirmed"])
        self.assertGreater(pushed["uploadedBytes"], 0)
        pulled = self.server.pull(self.receiver, None, approved_policy=self.policy.digest)
        self.assertEqual(pulled["downloadedBytes"], pushed["uploadedBytes"])
        self.assertIsNone(self.receiver.head())
        self.receiver.publish(first, None)
        (self.work / "plugins/Core/config.yml").write_bytes(b"second")
        second = self.capture(descriptor("rev-2", "rev-1"), first)
        self.assertEqual(self.push(second)["uploadedBytes"], 6)
        self.assertEqual(self.server.pull(self.receiver, second, approved_policy=self.policy.digest)["downloadedBytes"], 6)
        self.assertEqual(self.receiver.head(), first)
        self.receiver.publish(second, first)
        self.receiver.verify(self.receiver.get(second))
        self.assertTrue(self.push(second)["alreadyPublished"])

    def test_reject_consent_policy_stale_parent_and_bad_plan(self):
        first = self.capture(self.desc, None)
        with self.assertRaises(model.InvalidData):
            self.server.push(self.sender, first, approved_policy=self.policy.digest)
        self.assertEqual(self.server.calls, [])
        self.server.bad_plan = True
        with self.assertRaises(api.ApiFailure):
            self.push(first)
        self.assertFalse(self.server.active)
        self.assertIsNone(self.server.current)
        self.server.bad_plan = False
        self.push(first)
        with self.assertRaises(model.InvalidData):
            self.server.pull(self.receiver, first, approved_policy="0"*64)
        self.assertIsNone(self.receiver.head())
        other = self.capture(descriptor("rival"), None)
        with self.assertRaises(api.ApiFailure):
            self.push(other)
        self.assertEqual(self.server.current, first)

    def test_corrupt_pull_never_publishes(self):
        first = self.capture(self.desc, None)
        self.push(first)
        self.server.corrupt = True
        with self.assertRaises(revisions.RevisionFailure):
            self.server.pull(self.receiver, first, approved_policy=self.policy.digest)
        self.assertIsNone(self.receiver.head())
        self.assertFalse((self.receiver.revisions_dir / first).exists())


if __name__ == "__main__":
    unittest.main()

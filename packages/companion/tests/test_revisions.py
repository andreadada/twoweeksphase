import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from twp_companion import cache, exchange, instance, model, revisions
from common import SERVER, CORE, FEATURE, descriptor_raw


def descriptor(revision="rev-1", parent=None):
    raw = descriptor_raw()
    raw["revisionId"], raw["parentRevisionId"] = revision, parent
    return instance.Instance.parse(raw)


def policy_raw():
    return {"schemaVersion": 1, "worldRoots": ["world", "world_nether", "world_the_end"],
            "configPaths": ["bukkit.yml", "config/paper-global.yml"],
            "pluginState": {"schemaVersion": 1, "worldId": "world-fixture", "entries": [
                {"pluginId": "core", "directory": "Core", "path": "config.yml", "kind": "configuration"},
                {"pluginId": "core", "directory": "Core", "path": "data/removed.json", "kind": "data"},
                {"pluginId": "core", "directory": "Core", "path": "data/added.json", "kind": "data"},
            ]}}


def working(root):
    root.mkdir()
    (root / "world/region").mkdir(parents=True)
    (root / "world_nether").mkdir()
    (root / "world_the_end").mkdir()
    (root / "plugins/Core/data").mkdir(parents=True)
    (root / "config").mkdir()
    for path, data in {
        "server.jar": SERVER, "plugins/core.jar": CORE, "plugins/feature.jar": FEATURE,
        "world/level.dat": b"synthetic-world",
        "world/region/r.-1.0.mca": b"A" * revisions.CHUNK_BYTES + b"B" * revisions.CHUNK_BYTES + b"tail",
        "world_nether/level.dat": b"nether", "world_the_end/level.dat": b"end",
        "world/session.lock": b"transient", "bukkit.yml": b"synthetic-config",
        "config/paper-global.yml": b"synthetic-paper-config",
        "plugins/Core/config.yml": b"first", "plugins/Core/data/removed.json": b"old",
        "plugins/Core/secret.yml": b"not selected", "server.properties": b"host local",
    }.items():
        (root / path).write_bytes(data)
    return root


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = working(self.root / "work")
        self.descriptor = descriptor()
        self.policy = revisions.Policy.parse(policy_raw(), self.descriptor)
        self.store = revisions.Store(self.root / "store-a", self.descriptor.world_id)
        self.other = revisions.Store(self.root / "store-b", self.descriptor.world_id)
        self.cache = cache.Cache(self.root / "cache")
        for path, artifact in self.descriptor.destinations():
            self.cache.add(self.work / path, artifact)
        self.approvals = set(self.descriptor.artifacts())

    def first(self):
        result = self.store.capture(self.work, self.descriptor, self.policy, None, reviewed_offline=True)
        self.assertIsNone(self.store.head())
        self.store.publish(result["manifestId"], None)
        return result["manifestId"]

    def second(self, first):
        path = self.work / "world/region/r.-1.0.mca"
        with path.open("r+b") as stream:
            stream.seek(revisions.CHUNK_BYTES)
            stream.write(b"C" * revisions.CHUNK_BYTES)
        (self.work / "plugins/Core/config.yml").write_bytes(b"second")
        (self.work / "plugins/Core/data/removed.json").unlink()
        (self.work / "plugins/Core/data/added.json").write_bytes(b"new")
        next_descriptor = descriptor("rev-2", "rev-1")
        result = self.store.capture(self.work, next_descriptor, self.policy, first, reviewed_offline=True)
        return result["manifestId"], result

    def test_roundtrip_full_and_incremental_exchange(self):
        first = self.first()
        old = self.store.get(first)
        self.assertEqual(self.store.head(), first)
        paths = {f.path for f in old.files}
        self.assertIn("world_nether/level.dat", paths)
        self.assertIn("world_the_end/level.dat", paths)
        self.assertIn("plugins/Core/config.yml", paths)
        for excluded in ("server.jar", "plugins/core.jar", "plugins/Core/secret.yml",
                         "server.properties", "world/session.lock"):
            self.assertNotIn(excluded, paths)
        full = self.root / "full"
        exchange.export_bundle(self.store, first, full)
        exchange.import_bundle(self.other, full, self.policy.digest)
        self.other.publish(first, None)

        second, captured = self.second(first)
        self.assertEqual(self.store.head(), first)
        self.assertLess(captured["newObjectBytes"], captured["logicalBytes"])
        self.store.publish(second, first)
        offered = self.root / "offer.json"
        exchange.offer(self.store, second, offered)
        incoming = exchange.manifest_from_file(offered, self.other.world_id)
        need = exchange.request(self.other, incoming, self.policy.digest)
        self.assertEqual(len(need["missingObjects"]), 3)
        delta = self.root / "delta"
        exported = exchange.export_bundle(self.store, second, delta, need)
        self.assertEqual(exported["exportedObjectBytes"], revisions.CHUNK_BYTES + len(b"second") + len(b"new"))
        imported = exchange.import_bundle(self.other, delta, self.policy.digest)
        self.assertEqual(imported["importedObjectBytes"], exported["exportedObjectBytes"])
        self.assertGreater(imported["reusedObjectBytes"], revisions.CHUNK_BYTES)
        self.assertEqual(self.other.head(), first)
        self.other.publish(second, first)

        stage = self.root / "restored"
        receipt = self.other.stage(second, self.cache, self.approvals, self.policy.digest, stage)
        self.assertFalse(receipt["launchReady"])
        self.assertFalse((stage / ".incomplete").exists())
        self.assertEqual((stage / "world/region/r.-1.0.mca").read_bytes(),
                         (self.work / "world/region/r.-1.0.mca").read_bytes())
        self.assertEqual((stage / "plugins/Core/config.yml").read_bytes(), b"second")
        self.assertEqual((stage / "plugins/Core/data/added.json").read_bytes(), b"new")
        self.assertFalse((stage / "plugins/Core/data/removed.json").exists())
        self.assertEqual((stage / "plugins/core.jar").read_bytes(), CORE)
        self.assertFalse((stage / "server.properties").exists())
        # Mutable stage cannot alter immutable objects.
        (stage / "plugins/Core/config.yml").write_bytes(b"locally changed")
        self.other.verify(self.other.get(second))

    def test_competing_candidates_cas_and_immutable_history(self):
        first = self.first()
        second, _ = self.second(first)
        rival = self.store.capture(self.work, descriptor("rival", "rev-1"), self.policy, first,
                                   reviewed_offline=True)["manifestId"]
        self.store.publish(second, first)
        with self.assertRaises(revisions.RevisionFailure):
            self.store.publish(rival, first)
        with self.assertRaises(revisions.RevisionFailure):
            self.store.publish(rival, second)
        self.assertEqual(self.store.head(), second)
        self.store.verify(self.store.get(first))
        self.store.verify(self.store.get(rival))

    def test_corrupt_chunk_and_missing_bundle_do_not_change_head(self):
        first = self.first()
        bundle = self.root / "bundle"
        exchange.export_bundle(self.store, first, bundle)
        path = next((bundle / "objects").iterdir())
        data = path.read_bytes()
        path.write_bytes(b"x" * len(data))
        with self.assertRaises(revisions.RevisionFailure):
            exchange.import_bundle(self.other, bundle, self.policy.digest)
        self.assertIsNone(self.other.head())
        path.write_bytes(data)
        exchange.import_bundle(self.other, bundle, self.policy.digest)
        self.other.publish(first, None)
        second, _ = self.second(first)
        empty = self.root / "empty"
        exchange.export_bundle(self.store, second, empty, {
            "schemaVersion": 1, "worldId": self.other.world_id,
            "manifestId": second, "missingObjects": []})
        with self.assertRaises(revisions.RevisionFailure):
            exchange.import_bundle(self.other, empty, self.policy.digest)
        self.assertEqual(self.other.head(), first)
        chunk = next(iter(self.other.get(first).objects()))
        (self.other.objects_dir / chunk).write_bytes(b"corrupt")
        with self.assertRaises(revisions.RevisionFailure):
            self.other.verify(self.other.get(first))

    def test_stage_approval_and_interruption(self):
        first = self.first()
        with self.assertRaises(revisions.RevisionFailure):
            self.store.stage(first, self.cache, set(), self.policy.digest, self.root / "denied")
        self.assertFalse((self.root / "denied").exists())
        with self.assertRaises(revisions.RevisionFailure):
            self.store.stage(first, self.cache, self.approvals, "0" * 64, self.root / "denied")
        original = self.store._read_file
        def fail_write(file, output=None):
            if output is not None:
                raise revisions.RevisionFailure("synthetic write failure")
            return original(file)
        stage = self.root / "incomplete"
        with patch.object(self.store, "_read_file", side_effect=fail_write):
            with self.assertRaises(revisions.RevisionFailure):
                self.store.stage(first, self.cache, self.approvals, self.policy.digest, stage)
        self.assertTrue((stage / ".incomplete").exists())
        self.assertFalse((stage / "portable-receipt.json").exists())
        self.assertEqual(self.store.head(), first)

    def test_reject_unsafe_paths_policy_and_cross_world(self):
        first = self.first()
        value = self.store.get(first).as_dict()
        for path in ("../escape", "/absolute", "plugins/unknown/data", "world/a.jar",
                     "world/session.lock", "server.properties", "world/private.key", "world/a//b"):
            modified = copy.deepcopy(value)
            modified["files"][0]["path"] = path
            with self.subTest(path=path), self.assertRaises(model.InvalidData):
                revisions.Revision.parse(modified)
        modified = copy.deepcopy(value)
        modified["files"].append(dict(modified["files"][0], path="world/LEVEL.dat"))
        with self.assertRaises(model.InvalidData):
            revisions.Revision.parse(modified)
        raw = policy_raw()
        raw["worldRoots"] = ["world"]
        with self.assertRaises(model.InvalidData):
            revisions.Policy.parse(raw, self.descriptor)
        with self.assertRaises(revisions.RevisionFailure):
            revisions.Store(self.root / "store-a", "another-world")
        bundle = self.root / "bundle"
        exchange.export_bundle(self.store, first, bundle)
        with self.assertRaises(revisions.RevisionFailure):
            exchange.import_bundle(self.other, bundle, "0" * 64)

    def test_refuse_symlink_and_unreviewed_capture(self):
        with self.assertRaises(revisions.RevisionFailure):
            self.store.capture(self.work, self.descriptor, self.policy, None)
        (self.work / "world/linked").symlink_to(self.work / "world/level.dat")
        with self.assertRaises(revisions.RevisionFailure):
            self.store.capture(self.work, self.descriptor, self.policy, None, reviewed_offline=True)
        self.assertIsNone(self.store.head())

    def test_quota_and_stale_lock_leave_no_published_revision(self):
        tiny = revisions.Store(self.root / "tiny", self.descriptor.world_id, limit=1)
        with self.assertRaises(revisions.RevisionFailure):
            tiny.capture(self.work, self.descriptor, self.policy, None, reviewed_offline=True)
        self.assertIsNone(tiny.head())
        lock = self.store.root / ".writer-lock"
        lock.mkdir()
        with self.assertRaises(revisions.RevisionFailure):
            self.store.capture(self.work, self.descriptor, self.policy, None, reviewed_offline=True)
        self.assertTrue(lock.is_dir())

    def test_manifest_digest_is_deterministic_and_bad_chunk_layout_rejected(self):
        first = self.first()
        value = self.store.get(first).as_dict()
        shuffled = copy.deepcopy(value)
        shuffled["files"].reverse()
        self.assertEqual(revisions.Revision.parse(shuffled).manifest_id, first)
        modified = copy.deepcopy(value)
        modified["files"][0]["chunks"] = []
        with self.assertRaises(model.InvalidData):
            revisions.Revision.parse(modified)
        self.assertEqual(hashlib.sha256(revisions.canonical(value)).hexdigest(), first)


if __name__ == "__main__":
    unittest.main()

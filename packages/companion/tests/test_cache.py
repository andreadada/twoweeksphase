import copy
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from twp_companion import cache, instance
from common import CORE, FEATURE, SERVER, descriptor, descriptor_raw


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = cache.Cache(self.root / "cache")
        self.descriptor = descriptor()
        self.contents = {hashlib.sha256(data).hexdigest(): data for data in (SERVER, CORE, FEATURE)}

    def seed(self, store=None, descriptor_=None):
        store = store or self.store
        descriptor_ = descriptor_ or self.descriptor
        for digest, artifact in descriptor_.artifacts().items():
            source = self.root / ("source-" + digest)
            source.write_bytes(self.contents[digest])
            self.assertIn(store.add(source, artifact), ("stored", "reused"))

    def test_plan_and_verified_staging(self):
        manifest = self.descriptor
        approvals = set(manifest.artifacts())
        plan = self.store.plan(manifest, approvals)
        self.assertEqual(plan["missingArtifacts"], 3)
        self.assertFalse(plan["canStage"])
        self.seed()
        plan = self.store.plan(manifest, approvals)
        self.assertEqual(plan["verifiedArtifacts"], 3)
        self.assertEqual(plan["missingLogicalBytes"], 0)
        self.assertTrue(plan["canStage"])
        self.assertFalse(plan["launchReady"])
        dest = self.root / "stage"
        receipt = self.store.stage(manifest, approvals, dest)
        self.assertFalse(receipt["launchReady"])
        self.assertFalse(receipt["worldAndPluginStatePresent"])
        self.assertFalse((dest / ".incomplete").exists())
        self.assertEqual((dest / "server.jar").read_bytes(), SERVER)
        self.assertEqual((dest / "plugins/core.jar").read_bytes(), CORE)
        self.assertEqual((dest / "plugins/feature.jar").read_bytes(), FEATURE)
        self.assertTrue((dest / "stage-receipt.json").is_file())
        self.assertFalse((dest / "world").exists())
        # Mutable stage and cache are independent copies, never hardlinks.
        (dest / "plugins/core.jar").write_bytes(b"edited")
        core = next(p.artifact for p in manifest.plugins if p.id == "core")
        self.assertEqual(self.store.status(core), "verified")

    def test_deduplication_by_hash_and_explicit_reuse(self):
        raw = descriptor_raw()
        raw["plugins"][0]["artifact"] = copy.deepcopy(raw["plugins"][1]["artifact"])
        manifest = instance.Instance.parse(raw)
        self.seed(descriptor_=manifest)
        plan = self.store.plan(manifest, set(manifest.artifacts()))
        self.assertEqual(plan["uniqueArtifacts"], 2)
        self.assertEqual(plan["verifiedArtifacts"], 2)
        self.assertEqual(plan["stagedLogicalBytes"], len(SERVER) + 2 * len(CORE))
        artifact = manifest.plugins[0].artifact
        source = self.root / "reused-source"
        source.write_bytes(CORE)
        self.assertEqual(self.store.add(source, artifact), "reused")

    def test_corruption_requires_reverification_and_can_be_repaired(self):
        artifact = self.descriptor.runtime.server
        source = self.root / "source"
        source.write_bytes(SERVER)
        self.store.add(source, artifact)
        target = self.store.root / artifact.sha256
        target.write_bytes(b"x" * len(SERVER))
        self.assertEqual(self.store.status(artifact), "invalid")
        self.assertEqual(self.store.add(source, artifact), "stored")
        self.assertEqual(self.store.status(artifact), "verified")

    def test_wrong_bytes_leave_no_partial_cache_object(self):
        artifact = self.descriptor.runtime.server
        source = self.root / "wrong"
        source.write_bytes(b"x" * len(SERVER))
        with self.assertRaises(cache.CacheFailure):
            self.store.add(source, artifact)
        self.assertEqual(self.store.status(artifact), "missing")
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_cache_size_limit_and_stale_lock(self):
        artifact = self.descriptor.runtime.server
        source = self.root / "source"
        source.write_bytes(SERVER)
        small = cache.Cache(self.root / "small-cache", limit=len(SERVER) - 1)
        with self.assertRaises(cache.CacheFailure):
            small.add(source, artifact)
        lock = self.store.root / ".writer-lock"
        lock.mkdir()
        with self.assertRaises(cache.CacheFailure):
            self.store.add(source, artifact)
        self.assertTrue(lock.is_dir())

    def test_stage_refuses_missing_approval_existing_destination_and_cache_child(self):
        self.seed()
        with self.assertRaises(cache.CacheFailure):
            self.store.stage(self.descriptor, set(), self.root / "unapproved")
        self.assertFalse((self.root / "unapproved").exists())
        approvals = set(self.descriptor.artifacts())
        existing = self.root / "existing"
        existing.mkdir()
        (existing / "valuable").write_text("keep")
        with self.assertRaises(cache.CacheFailure):
            self.store.stage(self.descriptor, approvals, existing)
        self.assertEqual((existing / "valuable").read_text(), "keep")
        with self.assertRaises(cache.CacheFailure):
            self.store.stage(self.descriptor, approvals, self.store.root / "stage")

    def test_interrupted_stage_leaves_marker_not_success_receipt(self):
        self.seed()
        original = cache.verified_copy

        def fail_on_copy(path, artifact, output=None):
            if output is not None:
                raise cache.CacheFailure("synthetic interrupted copy")
            return original(path, artifact, output)

        dest = self.root / "interrupted"
        with patch.object(cache, "verified_copy", side_effect=fail_on_copy):
            with self.assertRaises(cache.CacheFailure):
                self.store.stage(self.descriptor, set(self.descriptor.artifacts()), dest)
        self.assertTrue((dest / ".incomplete").is_file())
        self.assertFalse((dest / "stage-receipt.json").exists())
        self.assertEqual(self.store.status(self.descriptor.runtime.server), "verified")

    @unittest.skipUnless(os.name == "posix", "POSIX symlink and mode test")
    def test_symlink_and_insecure_cache_directory_rejected(self):
        artifact = self.descriptor.runtime.server
        source = self.root / "source"
        source.write_bytes(SERVER)
        link = self.root / "link"
        link.symlink_to(source)
        with self.assertRaises(cache.CacheFailure):
            self.store.add(link, artifact)
        target = self.store.root / artifact.sha256
        target.symlink_to(source)
        self.assertEqual(self.store.status(artifact), "invalid")
        with self.assertRaises(cache.CacheFailure):
            self.store.add(source, artifact)
        self.assertEqual(source.read_bytes(), SERVER)
        shared = self.root / "shared"
        shared.mkdir(mode=0o755)
        shared.chmod(0o755)
        with self.assertRaises(cache.CacheFailure):
            cache.Cache(shared)


if __name__ == "__main__":
    unittest.main()

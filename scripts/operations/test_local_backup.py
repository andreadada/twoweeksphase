import fcntl
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from local_backup import DB, LOCK, MANIFEST, backup, restore, verify, valid_blob_key


class LocalBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.live = self.root / "live"
        self.live.mkdir()
        (self.live / LOCK).touch()
        (self.live / "master.key").write_bytes(b"test master key")
        (self.live / "signing.secret").write_bytes(b"test signing secret")
        (self.live / "blobs" / "packs").mkdir(parents=True)
        (self.live / "blobs" / "packs" / "one.pack").write_bytes(b"complete-pack")
        (self.live / "blobs" / "packs" / "one.pack.ctype").write_text("application/octet-stream")
        (self.live / "blobs" / "packs" / ".twp-tmp-crashed").write_bytes(b"partial")
        with sqlite3.connect(self.live / DB) as db:
            db.executescript("""
                CREATE TABLE worlds(storage_provider TEXT, storage_account_id TEXT,
                  custom_icon_storage_key TEXT, deleted_at TEXT);
                CREATE TABLE snapshots(manifest_storage_key TEXT, packs_json TEXT);
                CREATE TABLE snapshot_files(storage_key TEXT);
                CREATE TABLE snapshot_packs(storage_key TEXT);
                INSERT INTO worlds VALUES('r2',NULL,NULL,NULL);
                INSERT INTO snapshot_packs VALUES('packs/one.pack');
                INSERT INTO snapshots VALUES(NULL,'[{"storageKey":"packs/one.pack"}]');
            """)
        self.target = self.root / "backup"

    def test_roundtrip_inventory_and_keys(self):
        backup(self.live, self.target)
        doc = verify(self.target)
        self.assertEqual(doc["ignored_incomplete_uploads"], 1)
        self.assertEqual(doc["referenced_objects"], 1)
        self.assertNotIn("blobs/packs/.twp-tmp-crashed", doc["files"])
        restored = self.root / "restored"
        restore(self.target, restored)
        self.assertEqual((restored / "master.key").read_bytes(), b"test master key")
        self.assertEqual((restored / "blobs/packs/one.pack").read_bytes(), b"complete-pack")
        self.assertTrue((restored / LOCK).is_file())
        with sqlite3.connect(restored / DB) as db:
            self.assertEqual(db.execute("SELECT storage_key FROM snapshot_packs").fetchone(), ("packs/one.pack",))
        with self.assertRaises(ValueError):
            restore(self.target, restored)
        with self.assertRaises(ValueError):
            backup(self.live, self.target)

    def test_refuses_concurrent_server(self):
        with (self.live / LOCK).open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "Server is running"):
                backup(self.live, self.target)
        self.assertFalse(self.target.exists())

    def test_missing_legacy_lock_is_not_accepted(self):
        (self.live / LOCK).unlink()
        with self.assertRaises(ValueError):
            backup(self.live, self.target)
        self.assertFalse(self.target.exists())

    def test_missing_reference_is_not_a_valid_backup(self):
        with sqlite3.connect(self.live / DB) as db:
            db.execute("INSERT INTO snapshot_files VALUES('missing.pack')")
        with self.assertRaisesRegex(ValueError, "Referenced blob missing"):
            backup(self.live, self.target)
        self.assertFalse(self.target.exists())

    def test_refuses_managed_database(self):
        with sqlite3.connect(self.live / DB) as db:
            db.execute("CREATE TABLE managed_groups(owner TEXT)")
        with self.assertRaisesRegex(ValueError, "Managed cloud database"):
            backup(self.live, self.target)
        self.assertFalse(self.target.exists())

    def test_rejects_nonlocal_storage_binding(self):
        with sqlite3.connect(self.live / DB) as db:
            db.execute("UPDATE worlds SET storage_account_id='twp-owner/world'")
        with self.assertRaisesRegex(ValueError, "nonlocal"):
            backup(self.live, self.target)

    def test_corruption_and_extra_content(self):
        backup(self.live, self.target)
        pack = self.target / "blobs/packs/one.pack"
        original = pack.read_bytes()
        pack.write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify(self.target)
        pack.write_bytes(original)
        (self.target / "extra").write_bytes(b"untracked")
        with self.assertRaises(ValueError):
            verify(self.target)
        (self.target / "extra").unlink()
        verify(self.target)

    def test_malformed_manifest_and_traversal(self):
        backup(self.live, self.target)
        manifest = self.target / MANIFEST
        original = manifest.read_bytes()
        for payload in (
            b"[]", b'{"format":1,"format":1}', b'{"format":true}',
            json.dumps({"format":1,"scope":"standalone_full","files":{"../escape":{}}}).encode(),
        ):
            manifest.write_bytes(payload)
            with self.assertRaises(ValueError):
                verify(self.target)
        manifest.write_bytes(original)
        verify(self.target)

    def test_refuses_symlink_inputs_and_destinations(self):
        link = self.live / "blobs/link"
        link.symlink_to(self.live / "master.key")
        with self.assertRaises(ValueError):
            backup(self.live, self.target)
        link.unlink()
        self.target.symlink_to(self.root / "nonexistent")
        with self.assertRaises(ValueError):
            backup(self.live, self.target)

    def test_refuses_nested_destinations(self):
        with self.assertRaises(ValueError):
            backup(self.live, self.live / "nested")
        backup(self.live, self.target)
        with self.assertRaises(ValueError):
            restore(self.target, self.target / "nested")

    def test_orphan_metadata_is_detected(self):
        (self.live / "blobs/orphan.ctype").write_text("text/plain")
        with self.assertRaisesRegex(ValueError, "Orphaned"):
            backup(self.live, self.target)

    def test_valid_key_rules(self):
        for key in ("packs/one.pack", "objects/ab/123", "icons/x.png"):
            self.assertTrue(valid_blob_key(key))
        for key in ("", "../escape", "/abs", "a//b", "a/.twp-tmp-x", "x.ctype", "a\\b", "a b", "a/./b"):
            self.assertFalse(valid_blob_key(key), key)


if __name__ == "__main__":
    unittest.main()

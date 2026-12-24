import copy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from twp_companion import instance, model, state
from common import descriptor, descriptor_raw


def policy_raw():
    return {"schemaVersion": 1, "worldId": "world-fixture", "entries": [
        {"pluginId": "core", "directory": "Core", "path": "config.yml", "kind": "configuration"},
        {"pluginId": "core", "directory": "Core", "path": "data/old.json", "kind": "data"},
        {"pluginId": "core", "directory": "Core", "path": "data/new.json", "kind": "data"},
        {"pluginId": "core", "directory": "Core", "path": "absent.txt", "kind": "data"},
        {"pluginId": "feature", "directory": "Feature", "path": "settings.yml", "kind": "configuration"},
    ]}


class StateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "plugins/Core/data").mkdir(parents=True)
        (self.root / "plugins/Feature").mkdir()
        (self.root / "plugins/Core/config.yml").write_text("enabled: true")
        (self.root / "plugins/Core/data/old.json").write_text("{}")
        (self.root / "plugins/Feature/settings.yml").write_text("example")
        self.descriptor = descriptor()
        self.policy = state.Policy.parse(policy_raw(), self.descriptor)

    def test_inventory_and_comparison_no_raw_paths(self):
        before = state.inventory(self.root, self.descriptor, self.policy, reviewed_offline=True)
        wire = json.dumps(before)
        self.assertNotIn("config.yml", wire)
        self.assertNotIn("enabled: true", wire)
        self.assertNotIn(str(self.root), wire)
        (self.root / "plugins/Core/config.yml").write_text("enabled: false")
        (self.root / "plugins/Core/data/old.json").unlink()
        (self.root / "plugins/Core/data/new.json").write_text('{"new":true}')
        raw = descriptor_raw()
        raw["revisionId"] = "rev-3"
        new = instance.Instance.parse(raw)
        after = state.inventory(self.root, new, self.policy, reviewed_offline=True)
        result = state.compare(before, after)
        self.assertEqual(result["totals"]["added"], 1)
        self.assertEqual(result["totals"]["removed"], 1)
        self.assertEqual(result["totals"]["modified"], 1)
        self.assertEqual(result["totals"]["unchanged"], 1)
        self.assertEqual(result["totals"]["absentBoth"], 1)
        self.assertEqual(result["plugins"]["core"]["modified"], 1)
        self.assertFalse(result["consistentBackupVerified"])

    def test_review_and_identity_required(self):
        with self.assertRaises(model.InvalidData):
            state.inventory(self.root, self.descriptor, self.policy)
        raw = policy_raw()
        raw["worldId"] = "other-world"
        with self.assertRaises(model.InvalidData):
            state.Policy.parse(raw, self.descriptor)
        data = state.inventory(self.root, self.descriptor, self.policy, reviewed_offline=True)
        altered = copy.deepcopy(data)
        altered["policyDigest"] = "a" * 64
        with self.assertRaises(model.InvalidData):
            state.compare(data, altered)

    def test_sensitive_traversal_collision_and_executable_policy_rejected(self):
        for bad in ("../escape", "/absolute", "data\\file", ".env", "credentials.yml",
                    "private.key", "database.db-wal", "plugin.jar", "con.txt", "a//b", "passwords/config.yml"):
            raw = policy_raw()
            raw["entries"][0]["path"] = bad
            with self.subTest(bad=bad), self.assertRaises(model.InvalidData):
                state.Policy.parse(raw, self.descriptor)
        raw = policy_raw()
        raw["entries"].append(dict(raw["entries"][0], path="CONFIG.YML"))
        with self.assertRaises(model.InvalidData):
            state.Policy.parse(raw, self.descriptor)
        raw = policy_raw()
        raw["entries"][0]["pluginId"] = "not-declared"
        with self.assertRaises(model.InvalidData):
            state.Policy.parse(raw, self.descriptor)

    def test_sqlite_metadata_only_and_sidecars_refused(self):
        db = self.root / "plugins/Core/state.db"
        connection = sqlite3.connect(db)
        try:
            connection.execute("CREATE TABLE sample (value TEXT)")
            connection.execute("INSERT INTO sample VALUES ('test')")
            connection.commit()
        finally:
            connection.close()
        raw = {"schemaVersion": 1, "worldId": "world-fixture", "entries": [
            {"pluginId": "core", "directory": "Core", "path": "state.db", "kind": "sqlite"},
        ]}
        policy = state.Policy.parse(raw, self.descriptor)
        data = state.inventory(self.root, self.descriptor, policy, reviewed_offline=True)
        self.assertTrue(data["entries"][0]["present"])
        self.assertFalse(data["consistentBackupVerified"])
        sidecar = db.with_name("state.db-wal")
        sidecar.write_bytes(b"synthetic")
        with self.assertRaises(model.InvalidData):
            state.inventory(self.root, self.descriptor, policy, reviewed_offline=True)

    @unittest.skipUnless(os.name == "posix", "symlink test")
    def test_symlink_file_and_parent_refused(self):
        target = self.root / "private.txt"
        target.write_text("not approved")
        link = self.root / "plugins/Core/config.yml"
        link.unlink()
        link.symlink_to(target)
        with self.assertRaises(model.InvalidData):
            state.inventory(self.root, self.descriptor, self.policy, reviewed_offline=True)
        link.unlink()
        link.write_text("safe")
        (self.root / "plugins/Core/data/old.json").unlink()
        (self.root / "plugins/Core/data").rmdir()
        (self.root / "plugins/Core/data").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(model.InvalidData):
            state.inventory(self.root, self.descriptor, self.policy, reviewed_offline=True)

    def test_forged_inventory_invalid(self):
        data = state.inventory(self.root, self.descriptor, self.policy, reviewed_offline=True)
        for mutate in (
            lambda x: x.update(consistentBackupVerified=True),
            lambda x: x["entries"].append(copy.deepcopy(x["entries"][0])),
            lambda x: x["entries"][0].update(size=-1),
            lambda x: x["entries"][0].update(fileId="../path"),
            lambda x: x["entries"][0].update(present=False, size=1, sha256=None),
            lambda x: x["entries"][0].update(path="private"),
        ):
            value = copy.deepcopy(data)
            mutate(value)
            with self.assertRaises(model.InvalidData):
                state.validate(value)


if __name__ == "__main__":
    unittest.main()

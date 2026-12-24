import copy
from pathlib import Path
import tempfile
import unittest

from twp_companion import cache, instance, instance_report, mobile, model, state
from common import descriptor, descriptor_raw
from test_mobile import complete


class InstanceReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = cache.Cache(self.root / "cache")
        self.current = descriptor()

    def test_empty_cache_and_missing_evidence_are_clear(self):
        value = instance_report.assemble(self.current, self.cache, set())
        output = instance_report.render(value, generated_at="test-time")
        for text in ("Instance dashboard", "Artifact staging is blocked", "Launch is not enabled",
                     "No earlier descriptor selected", "No pair of reviewed state inventories",
                     "No matching test evidence", "test-time", "iOS and Android"):
            self.assertIn(text, output)
        self.assertNotIn("https://example.invalid", output)
        self.assertNotIn(str(self.root), output)

    def test_plugin_change_and_state_inventories(self):
        raw = descriptor_raw()
        raw["revisionId"] = "rev-1"
        raw["parentRevisionId"] = None
        raw["plugins"][0]["version"] = "1.5"
        before = instance.Instance.parse(raw)
        policy = state.Policy.parse({"schemaVersion": 1, "worldId": "world-fixture", "entries": [
            {"pluginId": "core", "directory": "Core", "path": "config.yml", "kind": "configuration"},
        ]}, self.current)
        (self.root / "plugins/Core").mkdir(parents=True)
        config = self.root / "plugins/Core/config.yml"
        config.write_text("test-before")
        old = state.inventory(self.root, before, policy, reviewed_offline=True)
        config.write_text("test-after")
        new = state.inventory(self.root, self.current, policy, reviewed_offline=True)
        value = instance_report.assemble(self.current, self.cache, set(), before=before,
                                         state_before=old, state_after=new)
        output = instance_report.render(value)
        self.assertIn("1.5 → 2.0", output)
        self.assertIn("rev-1 → rev-2", output)
        self.assertNotIn("config.yml", output)
        self.assertNotIn("test-after", output)
        self.assertEqual(value["stateDiff"]["totals"]["modified"], 1)
        with self.assertRaises(model.InvalidData):
            instance_report.assemble(self.current, self.cache, set(), state_before=old)
        bad = copy.deepcopy(new)
        bad["revisionId"] = "wrong"
        with self.assertRaises(model.InvalidData):
            instance_report.assemble(self.current, self.cache, set(), state_before=old, state_after=bad)

    def test_evidence_must_match_runtime_and_both_declared_bridges(self):
        raw = descriptor_raw()
        raw["crossplay"] = {"enabled": True, "geyserPluginId": "feature", "floodgatePluginId": "core"}
        current = instance.Instance.parse(raw)
        evidence = complete()
        evidence["runtime"].update(minecraftVersion=current.runtime.minecraft_version,
                                   paperBuild=current.runtime.build, geyserVersion="2.0", floodgateVersion="1.0")
        value = instance_report.assemble(current, self.cache, set(), evidence=evidence)
        output = instance_report.render(value)
        self.assertIn("Bedrock Android", output)
        self.assertIn("Bedrock iOS / iPadOS", output)
        self.assertIn("Recorded pass", output)
        self.assertIn("Self-reported evidence", output)
        evidence["runtime"]["geyserVersion"] = "wrong"
        with self.assertRaises(model.InvalidData):
            instance_report.assemble(current, self.cache, set(), evidence=evidence)
        with self.assertRaises(model.InvalidData):
            instance_report.assemble(self.current, self.cache, set(), evidence=complete())


if __name__ == "__main__":
    unittest.main()

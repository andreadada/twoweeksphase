import copy
import json
from pathlib import Path
import tempfile
import unittest

from twp_companion import instance, model
from common import CORE, descriptor, descriptor_raw, artifact


class InstanceTests(unittest.TestCase):
    def test_pins_and_dependency_order(self):
        result = descriptor()
        self.assertEqual([p.id for p in result.plugins], ["core", "feature"])
        self.assertEqual([path for path, _ in result.destinations()],
                         ["server.jar", "plugins/core.jar", "plugins/feature.jar"])
        self.assertEqual(instance.Instance.parse(result.as_dict()), result)

    def test_bad_metadata_fails_closed(self):
        cases = [
            lambda x: x.update(schemaVersion=True),
            lambda x: x.update(worldId="../world"),
            lambda x: x.update(parentRevisionId=x["revisionId"]),
            lambda x: x.update(command="java -jar arbitrary.jar"),
            lambda x: x["runtime"].update(build="latest"),
            lambda x: x["runtime"].update(javaMajor=True),
            lambda x: x["runtime"].update(javaMajor=8),
            lambda x: x["runtime"]["server"].update(source="http://example.invalid/a.jar"),
            lambda x: x["runtime"]["server"].update(source="https://example.invalid/a.jar?token=secret"),
            lambda x: x["runtime"]["server"].update(source="https://user@example.invalid/a.jar"),
            lambda x: x["runtime"]["server"].update(size=0),
            lambda x: x["runtime"]["server"].update(size=instance.MAX_ARTIFACT + 1),
            lambda x: x["runtime"]["server"].update(sha256="X" * 64),
            lambda x: x["plugins"][0].update(id="../escape"),
            lambda x: x["plugins"][0].update(id="con"),
            lambda x: x["plugins"][0].update(id="aux.jar"),
            lambda x: x["plugins"][0].update(id="trailing."),
            lambda x: x["plugins"][0].update(id="Uppercase"),
            lambda x: x["plugins"][0].update(dependsOn=["missing"]),
            lambda x: x["plugins"][0].update(dependsOn=["feature"]),
            lambda x: x["plugins"][0].update(dependsOn=["core", "core"]),
            lambda x: x["plugins"][1].update(dependsOn=["feature"]),
            lambda x: x["plugins"].append(copy.deepcopy(x["plugins"][0])),
            lambda x: x["crossplay"].update(enabled=True),
            lambda x: x["crossplay"].update(geyserPluginId="core"),
        ]
        for number, mutate in enumerate(cases):
            data = descriptor_raw()
            mutate(data)
            with self.subTest(case=number), self.assertRaises(model.InvalidData):
                instance.Instance.parse(data)

    def test_crossplay_requires_declared_distinct_bridge_artifacts(self):
        raw = descriptor_raw()
        raw["crossplay"] = {"enabled": True, "geyserPluginId": "feature", "floodgatePluginId": "core"}
        result = instance.Instance.parse(raw)
        self.assertTrue(result.crossplay.enabled)
        raw["crossplay"]["floodgatePluginId"] = "feature"
        with self.assertRaises(model.InvalidData):
            instance.Instance.parse(raw)

    def test_duplicate_artifact_digest_dedup_and_conflict(self):
        raw = descriptor_raw()
        raw["plugins"][0]["artifact"] = copy.deepcopy(raw["plugins"][1]["artifact"])
        result = instance.Instance.parse(raw)
        self.assertEqual(len(result.artifacts()), 2)
        self.assertEqual(len(list(result.destinations())), 3)
        raw["plugins"][0]["artifact"]["size"] += 1
        with self.assertRaises(model.InvalidData):
            instance.Instance.parse(raw)

    def test_compare_detects_runtime_plugin_and_dependency_change(self):
        old = descriptor()
        raw = descriptor_raw()
        raw["revisionId"] = "rev-3"
        raw["runtime"]["build"] = "124"
        raw["plugins"][0]["version"] = "2.1"
        raw["plugins"][0]["dependsOn"] = []
        raw["plugins"][0]["artifact"] = artifact(CORE, "feature-replacement")
        new = instance.Instance.parse(raw)
        result = instance.compare_instances(old, new)
        self.assertTrue(result["runtimeChanged"])
        self.assertEqual(result["plugins"]["modified"][0]["id"], "feature")
        self.assertTrue(result["plugins"]["modified"][0]["dependencyChanged"])
        self.assertTrue(result["plugins"]["modified"][0]["artifactChanged"])
        self.assertFalse(result["pluginDataCompared"])
        raw["worldId"] = "another-world"
        with self.assertRaises(model.InvalidData):
            instance.compare_instances(old, instance.Instance.parse(raw))

    def test_added_removed_and_unchanged_plugins(self):
        raw = descriptor_raw()
        old = instance.Instance.parse(raw)
        raw["plugins"] = [raw["plugins"][1],
                          {"id": "new", "version": "1.0", "artifact": artifact(b"new"), "dependsOn": []}]
        raw["revisionId"] = "rev-3"
        changes = instance.compare_instances(old, instance.Instance.parse(raw))["plugins"]
        self.assertEqual([x["id"] for x in changes["added"]], ["new"])
        self.assertEqual([x["id"] for x in changes["removed"]], ["feature"])
        self.assertEqual([x["id"] for x in changes["unchanged"]], ["core"])

    def test_local_approval_is_explicit_and_strict(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "approvals.json"
            digest = descriptor().runtime.server.sha256
            path.write_text(json.dumps({"schemaVersion": 1, "approvedDigests": [digest]}), encoding="utf-8")
            self.assertEqual(instance.load_approvals(path), {digest})
            self.assertEqual(instance.load_approvals(None), set())
            for content in (
                '{"schemaVersion":1,"schemaVersion":1,"approvedDigests":[]}',
                json.dumps({"schemaVersion": 1, "approvedDigests": [digest, digest]}),
                json.dumps({"schemaVersion": 1, "approvedDigests": [], "launch": True}),
            ):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(model.InvalidData):
                    instance.load_approvals(path)


if __name__ == "__main__":
    unittest.main()

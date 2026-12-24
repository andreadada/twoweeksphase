import copy
import unittest

from twp_companion import demo, model
from common import snapshot_wire, world_wire


class ModelTests(unittest.TestCase):
    def test_world_projection_omits_private_data(self):
        value = model.world(world_wire())
        self.assertEqual(value["id"], "demo-world")
        for key in ("ownerUuid", "activeJoinTarget", "storageAccountEmail", "customIconDownload"):
            self.assertNotIn(key, value)
        self.assertNotIn("private-", str(value))

    def test_world_unknown_status_and_bad_values(self):
        for key, invalid in (("id", "../world"), ("name", "\ud800"), ("memberCount", True),
                             ("onlinePlayerCount", -1), ("status", "unknown"),
                             ("lastSnapshotAt", "yesterday")):
            value = world_wire()
            value[key] = invalid
            with self.subTest(key=key), self.assertRaises(model.InvalidData):
                model.world(value)

    def test_world_duplicates_rejected(self):
        raw = world_wire()
        with self.assertRaises(model.InvalidData):
            model.worlds([raw, raw])

    def test_history_is_sorted_and_sanitized(self):
        rows = model.history(list(reversed(snapshot_wire())))
        self.assertEqual([x["snapshotId"] for x in rows], ["demo-42", "demo-41", "demo-40"])
        self.assertNotIn("createdByUuid", rows[0])
        self.assertEqual(model.choose_pair(rows), ("demo-41", "demo-42"))
        self.assertEqual(model.choose_pair(rows, "demo-40", "demo-42"), ("demo-40", "demo-42"))
        self.assertIsNone(model.choose_pair(rows[:1]))
        self.assertIsNone(model.choose_pair([]))

    def test_history_invalid_and_ambiguous_pairs(self):
        raw = snapshot_wire()
        raw[1]["isLatest"] = True
        with self.assertRaises(model.InvalidData):
            model.history(raw)
        rows = model.history(snapshot_wire())
        for pair in (("missing", "demo-42"), ("demo-42", None), (None, "demo-42")):
            with self.subTest(pair=pair), self.assertRaises(model.InvalidData):
                model.choose_pair(rows, *pair)
        raw = snapshot_wire()
        for row in raw:
            row["isLatest"] = False
        with self.assertRaises(model.InvalidData):
            model.choose_pair(model.history(raw))

    def test_latest_marker_not_assumed_from_position(self):
        raw = snapshot_wire()
        raw[0]["isLatest"] = False
        raw[1]["isLatest"] = True
        self.assertEqual(model.choose_pair(model.history(raw)), ("demo-40", "demo-41"))

    def test_comparison_identity_categories_and_counts(self):
        _, _, result = demo.sample()
        projected = model.comparison(result, "demo-world", "demo-41", "demo-42")
        self.assertEqual(projected["totals"]["modified"]["files"], 6)
        for change in (
            lambda x: x.update(worldId="another"),
            lambda x: x.update(formatVersion=True),
            lambda x: x["categories"].update(unknown=x["totals"]),
            lambda x: x["categories"]["regions"]["added"].update(files=999),
            lambda x: x["totals"]["modified"].update(afterBytes=-1),
            lambda x: x["totals"]["added"].update(files=True),
            lambda x: x["totals"]["unchanged"].update(bytes=2**53),
            lambda x: x["totals"]["added"].update(secret="never"),
        ):
            data = copy.deepcopy(result)
            change(data)
            with self.assertRaises(model.InvalidData):
                model.comparison(data, "demo-world", "demo-41", "demo-42")

    def test_timestamp_bounds(self):
        for invalid in ("2026-02-31T12:00:00Z", "2026-12-24T12:00:00+01:00",
                        "2026-12-24", "2026-12-24T12:00:00.1234567Z"):
            with self.subTest(invalid=invalid), self.assertRaises(model.InvalidData):
                model.timestamp(invalid)

    def test_duplicate_json_fields(self):
        with self.assertRaises(model.InvalidData):
            model.unique_json_fields([("field", 1), ("field", 2)])


if __name__ == "__main__":
    unittest.main()

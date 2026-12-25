import copy
import unittest

from twp_companion import mobile, model


def evidence():
    return {"schemaVersion": 1, "sourceCommit": "a" * 40,
            "runtime": {"minecraftVersion": "test-version", "paperBuild": "test-build",
                        "geyserVersion": "test-geyser", "floodgateVersion": "test-floodgate",
                        "transport": "authorized-tunnel"},
            "records": []}


def record(platform, topology, *, handoff="not-run"):
    return {"platform": platform, "topology": topology, "osVersion": "test-os",
            "gameVersion": "test-game", "sessionId": "test-" + topology,
            "recordedAt": "2026-12-24T12:00:00Z",
            "checks": {key: "pass" for key in mobile.CASES},
            "handoff": {key: handoff for key in mobile.HANDOFF_CASES}}


def complete(*, handoff="not-run"):
    value = evidence()
    value["records"] = [record(p, t, handoff=handoff)
                        for p in mobile.PLATFORMS for t in mobile.TOPOLOGIES]
    return value


class MobileTests(unittest.TestCase):
    def test_empty_template_is_not_ready(self):
        result = mobile.evaluate(evidence())
        self.assertEqual(result["requiredPlatformTopologyPairs"], 8)
        self.assertEqual(len(result["missing"]), 8)
        self.assertFalse(result["recordedCrossplayChecksPass"])
        self.assertFalse(result["independentlyVerified"])
        self.assertFalse(result["consoleSupportClaim"])

    def test_ios_and_android_are_required_on_both_topologies(self):
        for platform in ("bedrock-ios", "bedrock-android"):
            value = complete()
            value["records"] = [r for r in value["records"] if r["platform"] != platform]
            result = mobile.evaluate(value)
            self.assertEqual(len(result["missing"]), 2)
            self.assertFalse(result["recordedCrossplayChecksPass"])

    def test_mixed_play_must_use_shared_session_id(self):
        value = complete()
        value["records"][-1]["sessionId"] = "different-session"
        result = mobile.evaluate(value)
        self.assertEqual(result["mixedPlaySessionMismatches"], ["remote"])
        self.assertFalse(result["recordedCrossplayChecksPass"])

    def test_failure_pending_and_separate_handoff_gate(self):
        value = complete()
        result = mobile.evaluate(value)
        self.assertTrue(result["recordedCrossplayChecksPass"])
        self.assertFalse(result["recordedHandoffChecksPass"])
        value["records"][0]["checks"]["inventory"] = "fail"
        self.assertFalse(mobile.evaluate(value)["recordedCrossplayChecksPass"])
        value["records"][0]["checks"]["inventory"] = "not-run"
        self.assertFalse(mobile.evaluate(value)["recordedCrossplayChecksPass"])
        value = complete(handoff="pass")
        self.assertTrue(mobile.evaluate(value)["recordedHandoffChecksPass"])
        value["records"][-1]["handoff"]["staleHostDenied"] = "fail"
        self.assertFalse(mobile.evaluate(value)["recordedHandoffChecksPass"])
        self.assertTrue(mobile.evaluate(value)["recordedCrossplayChecksPass"])

    def test_evidence_has_no_unverified_claim_or_private_fields(self):
        value = complete(handoff="pass")
        self.assertFalse(mobile.evaluate(value)["independentlyVerified"])
        for mutate in (
            lambda x: x.update(sourceCommit="main"),
            lambda x: x["runtime"].update(transport="unknown"),
            lambda x: x["records"][0].update(platform="switch"),
            lambda x: x["records"][0].update(sessionId=None),
            lambda x: x["records"][0].update(recordedAt=None),
            lambda x: x["records"][0].update(ipAddress="private"),
            lambda x: x["records"][0]["checks"].update(join="yes"),
            lambda x: x["records"][0]["checks"].pop("inventory"),
            lambda x: x["records"].append(copy.deepcopy(x["records"][0])),
        ):
            data = complete()
            mutate(data)
            with self.assertRaises(model.InvalidData):
                mobile.evaluate(data)


if __name__ == "__main__":
    unittest.main()

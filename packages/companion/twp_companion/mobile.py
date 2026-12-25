"""Evaluate explicitly recorded mobile test evidence, never run gameplay.

All required platforms and network topologies must pass. Shared session IDs
record the tester's claim of concurrent mixed play, not independent proof.
"""
from . import instance, model

PLATFORMS = ("java-pc", "bedrock-windows", "bedrock-android", "bedrock-ios")
TOPOLOGIES = ("lan", "remote")
CASES = ("join", "concurrentMixedPlay", "chat", "inventory", "reconnect",
         "stableIdentity", "nonmemberDenied")
HANDOFF_CASES = ("handoffReconnect", "handoffStatePreserved", "staleHostDenied")
OUTCOMES = {"pass", "fail", "not-run"}


def _outcome(value):
    if not isinstance(value, str) or value not in OUTCOMES:
        raise model.InvalidData("Unsupported test outcome.")
    return value


def _results(value, expected):
    data = instance.exact(value, expected)
    return {name: _outcome(data[name]) for name in expected}


def _record(value):
    data = instance.exact(value, {"platform", "topology", "osVersion", "gameVersion",
                                 "sessionId", "recordedAt", "checks", "handoff"})
    if data["platform"] not in PLATFORMS or data["topology"] not in TOPOLOGIES:
        raise model.InvalidData("Unknown platform or test topology.")
    session = data["sessionId"]
    if session is not None:
        session = model.identifier(session)
    checks = _results(data["checks"], CASES)
    handoff = _results(data["handoff"], HANDOFF_CASES)
    if session is None and (any(v == "pass" for v in checks.values()) or
                            any(v == "pass" for v in handoff.values())):
        raise model.InvalidData("Passing evidence requires a shared session identifier.")
    date = data["recordedAt"]
    if date is not None:
        date = model.timestamp(date)
    if date is None and any(v != "not-run" for v in (*checks.values(), *handoff.values())):
        raise model.InvalidData("Executed tests require a recording timestamp.")
    return {
        "platform": data["platform"], "topology": data["topology"],
        "osVersion": instance.pinned(data["osVersion"]), "gameVersion": instance.pinned(data["gameVersion"]),
        "sessionId": session, "recordedAt": date, "checks": checks, "handoff": handoff,
    }


def evaluate(value):
    data = instance.exact(value, {"schemaVersion", "sourceCommit", "runtime", "records"})
    if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
        raise model.InvalidData("Unsupported evidence schema.")
    commit = data["sourceCommit"]
    if (not isinstance(commit, str) or len(commit) != 40
            or any(c not in "0123456789abcdef" for c in commit)):
        raise model.InvalidData("An exact source commit SHA is required.")
    runtime = instance.exact(data["runtime"], {"minecraftVersion", "paperBuild", "geyserVersion",
                                               "floodgateVersion", "transport"})
    for key in ("minecraftVersion", "paperBuild", "geyserVersion", "floodgateVersion"):
        instance.pinned(runtime[key])
    if runtime["transport"] not in ("host-local", "authorized-tunnel", "gateway"):
        raise model.InvalidData("Unknown transport classification.")
    rows = model.array(data["records"])
    if len(rows) > len(PLATFORMS) * len(TOPOLOGIES):
        raise model.InvalidData("Too many evidence records.")
    records = {}
    for raw in rows:
        rec = _record(raw)
        key = (rec["platform"], rec["topology"])
        if key in records:
            raise model.InvalidData("Duplicate platform/topology evidence.")
        records[key] = rec

    missing, failed, pending, session_mismatches = [], [], [], []
    handoff_pending, handoff_failed = [], []
    for topology in TOPOLOGIES:
        sessions = set()
        for platform in PLATFORMS:
            key = (platform, topology)
            rec = records.get(key)
            if rec is None:
                missing.append({"platform": platform, "topology": topology})
                if topology == "remote":
                    for case in HANDOFF_CASES:
                        handoff_pending.append({"platform": platform, "case": case})
                continue
            if rec["checks"]["concurrentMixedPlay"] == "pass":
                sessions.add(rec["sessionId"])
            for case, status in rec["checks"].items():
                item = {"platform": platform, "topology": topology, "case": case}
                if status == "fail":
                    failed.append(item)
                elif status == "not-run":
                    pending.append(item)
            if topology == "remote":
                for case, status in rec["handoff"].items():
                    item = {"platform": platform, "case": case}
                    if status == "fail":
                        handoff_failed.append(item)
                    elif status == "not-run":
                        handoff_pending.append(item)
        if len(sessions) > 1:
            session_mismatches.append(topology)
    base_ready = not (missing or failed or pending or session_mismatches)
    return {
        "schemaVersion": 1, "sourceCommit": commit, "runtime": runtime,
        "requiredPlatforms": list(PLATFORMS), "requiredTopologies": list(TOPOLOGIES),
        "recordedPlatformTopologyPairs": len(records),
        "requiredPlatformTopologyPairs": len(PLATFORMS) * len(TOPOLOGIES),
        "missing": missing, "failed": failed, "pending": pending,
        "mixedPlaySessionMismatches": session_mismatches,
        "handoffPending": handoff_pending, "handoffFailed": handoff_failed,
        "recordedCrossplayChecksPass": base_ready,
        "recordedHandoffChecksPass": base_ready and not (handoff_pending or handoff_failed),
        "independentlyVerified": False,
        "consoleSupportClaim": False,
    }


def template(commit, runtime, versions):
    """Create an honest empty evidence matrix; never mark checks as passed."""
    version_rows=instance.exact(versions,set(PLATFORMS))
    records=[]
    for topology in TOPOLOGIES:
        for platform in PLATFORMS:
            pair=instance.exact(version_rows[platform],{"osVersion","gameVersion"})
            records.append({"platform":platform,"topology":topology,
                "osVersion":instance.pinned(pair["osVersion"]),
                "gameVersion":instance.pinned(pair["gameVersion"]),
                "sessionId":None,"recordedAt":None,
                "checks":{name:"not-run" for name in CASES},
                "handoff":{name:"not-run" for name in HANDOFF_CASES}})
    value={"schemaVersion":1,"sourceCommit":commit,"runtime":runtime,"records":records}
    evaluate(value)
    return value

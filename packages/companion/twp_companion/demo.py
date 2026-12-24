"""Clearly synthetic fixtures for the offline UI; never interpreted as tests."""

from . import model


def sample():
    world = {
        "id": "demo-world", "name": "Survival Friends — demo", "status": "idle",
        "memberCount": 4, "onlinePlayerCount": 0, "lastSnapshotId": "demo-42",
        "lastSnapshotAt": "2026-12-24T12:00:00Z", "minecraftVersion": "example",
    }
    rows = [
        {"snapshotId": "demo-42", "createdAt": "2026-12-24T12:00:00Z", "fileCount": 68,
         "totalSize": 100_000_000, "totalCompressedSize": 50_000_000, "isLatest": True, "minecraftVersion": "example"},
        {"snapshotId": "demo-41", "createdAt": "2026-12-23T12:00:00Z", "fileCount": 66,
         "totalSize": 96_000_000, "totalCompressedSize": 49_000_000, "isLatest": False, "minecraftVersion": "example"},
        {"snapshotId": "demo-40", "createdAt": "2026-12-22T12:00:00Z", "fileCount": 65,
         "totalSize": 95_000_000, "totalCompressedSize": 47_000_000, "isLatest": False, "minecraftVersion": "example"},
    ]
    totals = {
        "added": {"files": 4, "bytes": 4_000_000},
        "removed": {"files": 2, "bytes": 1_000_000},
        "modified": {"files": 6, "beforeBytes": 5_000_000, "afterBytes": 6_000_000},
        "unchanged": {"files": 58, "bytes": 90_000_000},
    }
    data = {"formatVersion": 1, "worldId": "demo-world",
            "beforeSnapshotId": "demo-41", "afterSnapshotId": "demo-42",
            "totals": totals, "categories": {"regions": totals}}
    return world, model.history(rows), model.comparison(data, "demo-world", "demo-41", "demo-42")

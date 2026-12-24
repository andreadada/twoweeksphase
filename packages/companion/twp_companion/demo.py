"""Clearly synthetic fixtures for the offline UI; never interpreted as tests."""
from . import api, model


def _fixture_maps():
    # Abstract test file IDs and byte counts. No actual Minecraft or plugin
    # artifacts are shipped; this logic is solely for the disconnected demo.
    common = {f"same-{n}": ("same", 1_500_000) for n in range(57)}
    common["same-57"] = ("same", 4_500_000)
    old = dict(common)
    new = dict(common)
    for n in range(6):
        old[f"change-{n}"] = ("old", 800_000 if n < 5 else 1_000_000)
        new[f"change-{n}"] = ("new", 1_000_000)
    for n in range(2):
        old[f"removed-{n}"] = ("removed", 500_000)
    for n in range(4):
        new[f"added-{n}"] = ("added", 1_000_000)
    earlier = dict(old)
    del earlier["change-5"]
    return {"demo-40": earlier, "demo-41": old, "demo-42": new}


def _comparison(before, after):
    maps = _fixture_maps()
    if before not in maps or after not in maps:
        raise api.ApiFailure("Demo revision not found.", 404)
    old, new = maps[before], maps[after]
    totals = {
        "added": {"files": 0, "bytes": 0}, "removed": {"files": 0, "bytes": 0},
        "modified": {"files": 0, "beforeBytes": 0, "afterBytes": 0},
        "unchanged": {"files": 0, "bytes": 0},
    }
    for key in old.keys() | new.keys():
        if key not in old:
            totals["added"]["files"] += 1
            totals["added"]["bytes"] += new[key][1]
        elif key not in new:
            totals["removed"]["files"] += 1
            totals["removed"]["bytes"] += old[key][1]
        elif old[key] == new[key]:
            totals["unchanged"]["files"] += 1
            totals["unchanged"]["bytes"] += old[key][1]
        else:
            totals["modified"]["files"] += 1
            totals["modified"]["beforeBytes"] += old[key][1]
            totals["modified"]["afterBytes"] += new[key][1]
    result = {"formatVersion": 1, "worldId": "demo-world",
              "beforeSnapshotId": before, "afterSnapshotId": after,
              "totals": totals, "categories": {"regions": totals}}
    return model.comparison(result, "demo-world", before, after)


def sample():
    world = {
        "id": "demo-world", "name": "Survival Friends — demo", "status": "idle",
        "memberCount": 4, "onlinePlayerCount": 0, "lastSnapshotId": "demo-42",
        "lastSnapshotAt": "2026-12-24T12:00:00Z", "minecraftVersion": "example",
    }
    maps = _fixture_maps()
    rows = []
    for sid, date in (("demo-42", "2026-12-24"), ("demo-41", "2026-12-23"), ("demo-40", "2026-12-22")):
        size = sum(value[1] for value in maps[sid].values())
        rows.append({"snapshotId": sid, "createdAt": date + "T12:00:00Z",
                     "fileCount": len(maps[sid]), "totalSize": size,
                     "totalCompressedSize": size // 2, "isLatest": sid == "demo-42",
                     "minecraftVersion": "example"})
    return world, model.history(rows), _comparison("demo-41", "demo-42")


class DemoClient:
    """No network, credential prompt, files or real world access."""

    def worlds(self):
        return [sample()[0]]

    def history(self, world):
        if world != "demo-world":
            raise api.ApiFailure("Demo world not found.", 404)
        return sample()[1]

    def compare(self, world, before, after):
        if world != "demo-world":
            raise api.ApiFailure("Demo world not found.", 404)
        return _comparison(before, after)

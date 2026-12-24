"""Strict, privacy-minimizing projections of the public engine wire API."""
from datetime import datetime
import re

MAX_SAFE = (1 << 53) - 1
MAX_ROWS = 10_000
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
CATEGORIES = {
    "regions": "Regions and chunks",
    "players": "Player data",
    "datapacks": "Datapacks",
    "configuration": "Configuration",
    "worldData": "World data",
    "plugins": "Plugin directories",
    "other": "Other files",
}
STATUSES = {"idle", "hosting", "finalizing", "handoff"}


class InvalidData(ValueError):
    """Fixed diagnostic only; never include private remote response content."""


def identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise InvalidData("Invalid identifier.")
    return value


def text(value, maximum=160):
    if (not isinstance(value, str) or not value or len(value) > maximum
            or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value)):
        raise InvalidData("Invalid display text.")
    return value


def optional_text(value, maximum=160):
    return None if value is None else text(value, maximum)


def integer(value, maximum=MAX_SAFE):
    if type(value) is not int or not 0 <= value <= maximum:
        raise InvalidData("Invalid nonnegative integer.")
    return value


def boolean(value):
    if type(value) is not bool:
        raise InvalidData("Invalid boolean.")
    return value


def obj(value):
    if not isinstance(value, dict):
        raise InvalidData("Expected a JSON object.")
    return value


def array(value):
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise InvalidData("Unsupported list length or type.")
    return value


def timestamp(value):
    result = text(value, 40)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", result):
        raise InvalidData("Invalid UTC timestamp.")
    try:
        datetime.fromisoformat(result[:-1] + "+00:00")
    except ValueError:
        raise InvalidData("Invalid UTC timestamp.") from None
    return result


def world(value):
    data = obj(value)
    status = data.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        raise InvalidData("Unknown world status.")
    latest = data.get("lastSnapshotId")
    return {
        "id": identifier(data.get("id")),
        "name": text(data.get("name")),
        "status": status,
        "memberCount": integer(data.get("memberCount")),
        "onlinePlayerCount": integer(data.get("onlinePlayerCount")),
        "lastSnapshotId": None if latest is None else identifier(latest),
        "lastSnapshotAt": None if data.get("lastSnapshotAt") is None else timestamp(data["lastSnapshotAt"]),
        "minecraftVersion": optional_text(data.get("lastSnapshotMinecraftVersion"), 80),
    }


def snapshot(value):
    data = obj(value)
    return {
        "snapshotId": identifier(data.get("snapshotId")),
        "createdAt": timestamp(data.get("createdAt")),
        "fileCount": integer(data.get("fileCount")),
        "totalSize": integer(data.get("totalSize")),
        "totalCompressedSize": integer(data.get("totalCompressedSize")),
        "isLatest": boolean(data.get("isLatest")),
        "minecraftVersion": optional_text(data.get("minecraftVersion"), 80),
    }


def _unique(rows, key):
    if len({r[key] for r in rows}) != len(rows):
        raise InvalidData("Duplicate identifiers in server response.")
    return rows


def worlds(value):
    return _unique([world(x) for x in array(value)], "id")


def history(value):
    rows = _unique([snapshot(x) for x in array(value)], "snapshotId")
    if sum(r["isLatest"] for r in rows) > 1:
        raise InvalidData("Multiple latest snapshots.")
    return sorted(rows, key=lambda x: (datetime.fromisoformat(x["createdAt"][:-1] + "+00:00"),
                                       x["snapshotId"]), reverse=True)


def choose_pair(rows, before=None, after=None):
    """Both IDs explicit, or latest vs the closest older retained revision."""
    ids = {x["snapshotId"] for x in rows}
    if (before is None) != (after is None):
        raise InvalidData("Provide both revision identifiers or neither.")
    if before is not None:
        if identifier(before) not in ids or identifier(after) not in ids:
            raise InvalidData("A selected revision is not in this world's history.")
        return before, after
    if len(rows) < 2:
        return None
    latest = [x for x in rows if x["isLatest"]]
    if len(latest) != 1:
        raise InvalidData("No authoritative latest revision in history.")
    latest_id = latest[0]["snapshotId"]
    position = next(i for i, x in enumerate(rows) if x["snapshotId"] == latest_id)
    if position + 1 >= len(rows):
        return None
    return rows[position + 1]["snapshotId"], latest_id


def _counts(value, fields):
    data = obj(value)
    if set(data) != set(fields):
        raise InvalidData("Unsupported comparison counter.")
    return {key: integer(data[key]) for key in fields}


def changes(value):
    data = obj(value)
    if set(data) != {"added", "removed", "modified", "unchanged"}:
        raise InvalidData("Unsupported comparison shape.")
    return {
        "added": _counts(data["added"], ("files", "bytes")),
        "removed": _counts(data["removed"], ("files", "bytes")),
        "modified": _counts(data["modified"], ("files", "beforeBytes", "afterBytes")),
        "unchanged": _counts(data["unchanged"], ("files", "bytes")),
    }


def comparison(value, world_id, before, after):
    data = obj(value)
    if (type(data.get("formatVersion")) is not int or data["formatVersion"] != 1
            or data.get("worldId") != identifier(world_id)
            or data.get("beforeSnapshotId") != identifier(before)
            or data.get("afterSnapshotId") != identifier(after)):
        raise InvalidData("Comparison identity or version mismatch.")
    totals = changes(data.get("totals"))
    categories = obj(data.get("categories"))
    if set(categories) - set(CATEGORIES):
        raise InvalidData("Unknown comparison category.")
    categories = {key: changes(v) for key, v in categories.items()}
    for kind, counters in totals.items():
        for key, expected in counters.items():
            if sum(v[kind][key] for v in categories.values()) != expected:
                raise InvalidData("Comparison category totals do not match.")
    return {"formatVersion": 1, "worldId": world_id, "beforeSnapshotId": before,
            "afterSnapshotId": after, "totals": totals, "categories": categories}

def unique_json_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidData("Duplicate JSON field.")
        result[key] = value
    return result

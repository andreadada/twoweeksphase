"""Offline, explicitly allowlisted plugin-state inventory.

No automatic directory discovery, file contents, uploads or world writes.
This is metadata research, not a consistent backup or portable state engine.
The operator must stop the server and review each selected file for secrets.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from . import cache, instance, model

MAX_ENTRIES = 4096
MAX_FILE = 256 * 1024 * 1024
MAX_TOTAL = 2 * 1024 * 1024 * 1024
SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
KINDS = {"configuration", "data", "sqlite"}
SENSITIVE = ("secret", "credential", "password", "passwd", "token", "private", "apikey", "api_key")
SENSITIVE_SUFFIXES = (".key", ".pem", ".p12", ".pfx", ".jks", ".keystore", ".env",
                      "-wal", "-shm", "-journal", ".lock")


def _segment(value):
    if (not isinstance(value, str) or not SEGMENT.fullmatch(value) or value.endswith(".")
            or value.split(".")[0].lower() in instance.WINDOWS_DEVICES):
        raise model.InvalidData("Invalid portable state path segment.")
    lowered = value.lower()
    if any(word in lowered for word in SENSITIVE) or lowered.endswith(SENSITIVE_SUFFIXES):
        raise model.InvalidData("Sensitive or transient state paths are not supported.")
    return value


def _relative(value):
    if not isinstance(value, str) or len(value) > 512:
        raise model.InvalidData("Invalid state path.")
    parts = tuple(_segment(p) for p in value.split("/"))
    if not parts or parts[-1].lower().endswith((".jar", ".class", ".exe", ".dll", ".so", ".bat", ".sh", ".ps1")):
        raise model.InvalidData("Executable artifacts do not belong in plugin state.")
    return parts


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


@dataclass(frozen=True)
class Entry:
    plugin_id: str
    directory: str
    relative: tuple
    kind: str

    def as_dict(self):
        return {"pluginId": self.plugin_id, "directory": self.directory,
                "path": "/".join(self.relative), "kind": self.kind}

    @property
    def file_id(self):
        return hashlib.sha256(_canonical(self.as_dict())).hexdigest()


@dataclass(frozen=True)
class Policy:
    world_id: str
    entries: tuple

    @classmethod
    def parse(cls, raw, descriptor):
        data = instance.exact(raw, {"schemaVersion", "worldId", "entries"})
        if (type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1
                or data["worldId"] != descriptor.world_id):
            raise model.InvalidData("State policy identity or version mismatch.")
        rows = model.array(data["entries"])
        if len(rows) > MAX_ENTRIES:
            raise model.InvalidData("Too many explicit state paths.")
        known = {plugin.id for plugin in descriptor.plugins}
        entries, destinations, directories = [], set(), {}
        directory_owners = {}
        for raw in rows:
            row = instance.exact(raw, {"pluginId", "directory", "path", "kind"})
            pid = instance.plugin_id(row["pluginId"])
            if pid not in known:
                raise model.InvalidData("State policy refers to an undeclared plugin.")
            directory = _segment(row["directory"])
            parts = _relative(row["path"])
            kind = row["kind"]
            if not isinstance(kind, str) or kind not in KINDS:
                raise model.InvalidData("Unsupported state kind.")
            if kind == "sqlite" and not parts[-1].lower().endswith((".db", ".sqlite", ".sqlite3")):
                raise model.InvalidData("SQLite state must name an explicit database file.")
            if kind != "sqlite" and parts[-1].lower().endswith((".db", ".sqlite", ".sqlite3")):
                raise model.InvalidData("Database files require the SQLite state kind.")
            if pid in directories and directories[pid] != directory:
                raise model.InvalidData("A plugin must use one explicit data directory.")
            if directory.lower() in directory_owners and directory_owners[directory.lower()] != pid:
                raise model.InvalidData("Plugin data directory collision.")
            directories[pid] = directory
            directory_owners[directory.lower()] = pid
            destination = (directory.lower(), *(p.lower() for p in parts))
            if destination in destinations:
                raise model.InvalidData("Duplicate or case-colliding state path.")
            destinations.add(destination)
            entries.append(Entry(pid, directory, parts, kind))
        return cls(descriptor.world_id, tuple(sorted(entries, key=lambda x: x.file_id)))

    @property
    def digest(self):
        value = {"schemaVersion": 1, "worldId": self.world_id,
                 "entries": [entry.as_dict() for entry in self.entries]}
        return hashlib.sha256(_canonical(value)).hexdigest()


def _file_path(root, entry):
    # The root is chosen by a local operator; reject symlinks in every
    # traversed component. No wildcard, archive, or untrusted absolute path.
    current = root
    info = current.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise model.InvalidData("State root must be a real directory.")
    parts = ("plugins", entry.directory, *entry.relative)
    for index, part in enumerate(parts):
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return None
        final = index == len(parts) - 1
        if final:
            if not stat.S_ISREG(info.st_mode):
                raise model.InvalidData("State entry is not a regular file.")
        elif not stat.S_ISDIR(info.st_mode):
            raise model.InvalidData("State path contains a non-directory or symlink.")
    return current


def _sqlite_sidecars(path):
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise model.InvalidData("SQLite sidecar present; use a plugin-specific closed backup procedure.")


def _hash(path, kind, budget):
    if kind == "sqlite":
        _sqlite_sidecars(path)
    hasher, count = hashlib.sha256(), 0
    with cache._regular_reader(path) as (stream, info):
        if info.st_size > min(MAX_FILE, budget):
            raise model.InvalidData("State inventory size limit exceeded.")
        if kind == "sqlite":
            header = stream.read(16)
            if header != b"SQLite format 3\x00":
                raise model.InvalidData("Declared SQLite state lacks a valid SQLite header.")
            stream.seek(0)
        while True:
            block = stream.read(min(cache.CHUNK, min(MAX_FILE, budget) - count + 1))
            if not block:
                break
            count += len(block)
            if count > min(MAX_FILE, budget):
                raise model.InvalidData("State inventory size limit exceeded.")
            hasher.update(block)
        final = path.lstat()
        if (not stat.S_ISREG(final.st_mode) or not os.path.samestat(info, final)
                or final.st_size != info.st_size or final.st_mtime_ns != info.st_mtime_ns
                or count != info.st_size):
            raise model.InvalidData("State changed during inventory; stop the server before retrying.")
    if kind == "sqlite":
        _sqlite_sidecars(path)
    return hasher.hexdigest(), count


def inventory(root, descriptor, policy, *, reviewed_offline=False):
    if reviewed_offline is not True:
        raise model.InvalidData("Confirm the server is stopped and every selected file was reviewed for secrets.")
    if policy.world_id != descriptor.world_id:
        raise model.InvalidData("State policy belongs to another world.")
    root = Path(root)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise model.InvalidData("State root must be a real directory.")
    entries, consumed = [], 0
    for entry in policy.entries:
        path = _file_path(root, entry)
        sha, size = (None, 0) if path is None else _hash(path, entry.kind, MAX_TOTAL - consumed)
        consumed += size
        entries.append({"fileId": entry.file_id, "pluginId": entry.plugin_id,
                        "kind": entry.kind, "present": path is not None, "sha256": sha, "size": size})
    return {"schemaVersion": 1, "worldId": descriptor.world_id, "revisionId": descriptor.revision_id,
            "policyDigest": policy.digest, "entries": entries,
            "operatorConfirmedOfflineReview": True, "consistentBackupVerified": False}


def validate(value):
    data = instance.exact(value, {"schemaVersion", "worldId", "revisionId", "policyDigest", "entries",
                                  "operatorConfirmedOfflineReview", "consistentBackupVerified"})
    if (type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1
            or data["operatorConfirmedOfflineReview"] is not True
            or data["consistentBackupVerified"] is not False):
        raise model.InvalidData("Unsupported state inventory version or claims.")
    rows = model.array(data["entries"])
    if len(rows) > MAX_ENTRIES:
        raise model.InvalidData("Too many state entries.")
    entries, used = {}, 0
    for raw in rows:
        row = instance.exact(raw, {"fileId", "pluginId", "kind", "present", "sha256", "size"})
        fid = instance.digest(row["fileId"])
        pid = instance.plugin_id(row["pluginId"])
        kind = row["kind"]
        if not isinstance(kind, str) or kind not in KINDS or fid in entries:
            raise model.InvalidData("Invalid or duplicate state entry.")
        present = model.boolean(row["present"])
        size = model.integer(row["size"], MAX_FILE)
        sha = row["sha256"]
        if present:
            sha = instance.digest(sha)
        elif sha is not None or size != 0:
            raise model.InvalidData("Absent state must not declare bytes or a digest.")
        used += size
        if used > MAX_TOTAL:
            raise model.InvalidData("State inventory exceeds size limit.")
        entries[fid] = {"pluginId": pid, "kind": kind, "present": present, "sha256": sha, "size": size}
    return {"worldId": model.identifier(data["worldId"]), "revisionId": model.identifier(data["revisionId"]),
            "policyDigest": instance.digest(data["policyDigest"]), "entries": entries}


def _counts():
    return {"added": 0, "removed": 0, "modified": 0, "unchanged": 0, "absentBoth": 0,
            "addedBytes": 0, "removedBytes": 0, "modifiedBeforeBytes": 0, "modifiedAfterBytes": 0}


def compare(before, after):
    old, new = validate(before), validate(after)
    if (old["worldId"] != new["worldId"] or old["policyDigest"] != new["policyDigest"]
            or set(old["entries"]) != set(new["entries"])):
        raise model.InvalidData("Inventories must use the same world and identical reviewed state policy.")
    totals, by_plugin = _counts(), {}
    for fid, left in old["entries"].items():
        right = new["entries"][fid]
        if (left["pluginId"], left["kind"]) != (right["pluginId"], right["kind"]):
            raise model.InvalidData("State inventory metadata is inconsistent.")
        if not left["present"] and not right["present"]:
            delta = {"absentBoth": 1}
        elif not left["present"]:
            delta = {"added": 1, "addedBytes": right["size"]}
        elif not right["present"]:
            delta = {"removed": 1, "removedBytes": left["size"]}
        elif left["sha256"] == right["sha256"]:
            if left["size"] != right["size"]:
                raise model.InvalidData("Same state digest has inconsistent size.")
            delta = {"unchanged": 1}
        else:
            delta = {"modified": 1, "modifiedBeforeBytes": left["size"],
                     "modifiedAfterBytes": right["size"]}
        plugin = by_plugin.setdefault(left["pluginId"], _counts())
        for key, amount in delta.items():
            totals[key] += amount
            plugin[key] += amount
    return {"schemaVersion": 1, "worldId": old["worldId"],
            "beforeRevisionId": old["revisionId"], "afterRevisionId": new["revisionId"],
            "totals": totals, "plugins": dict(sorted(by_plugin.items())),
            "logicalMetadataOnly": True, "consistentBackupVerified": False}

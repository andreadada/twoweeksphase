"""Experimental instance descriptor and pinned artifact plan.

This is not the engine snapshot wire format. Descriptors are untrusted metadata:
they cannot execute code, download URLs, set process arguments or override paths.
"""
from dataclasses import dataclass
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from . import model

MAX_DESCRIPTOR = 1024 * 1024
MAX_ARTIFACT = 256 * 1024 * 1024
MAX_INSTANCE = 2 * 1024 * 1024 * 1024
MAX_PLUGINS = 128
SHA256 = re.compile(r"[0-9a-f]{64}")
PLUGIN_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}")
WINDOWS_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                   *(f"lpt{i}" for i in range(1, 10))}
PIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,79}")


def exact(value, keys):
    data = model.obj(value)
    if set(data) != set(keys):
        raise model.InvalidData("Unsupported instance descriptor fields.")
    return data


def pinned(value):
    if (not isinstance(value, str) or not PIN.fullmatch(value)
            or value.lower() in {"latest", "recommended", "auto", "stable", "snapshot"}):
        raise model.InvalidData("A pinned version or build is required.")
    return value


def digest(value):
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise model.InvalidData("Expected a lowercase SHA-256 digest.")
    return value


def plugin_id(value):
    if (not isinstance(value, str) or not PLUGIN_ID.fullmatch(value)
            or value.endswith(".") or value.split(".")[0] in WINDOWS_DEVICES):
        raise model.InvalidData("Invalid portable plugin identifier.")
    return value


def source_url(value):
    value = model.text(value, 512)
    # This URL records provenance only. No code ever fetches it.
    if any(ord(c) > 126 or c.isspace() for c in value) or "\\" in value or "@" in value:
        raise model.InvalidData("Invalid artifact provenance URL.")
    try:
        p = urlsplit(value)
        port = p.port
    except ValueError:
        raise model.InvalidData("Invalid artifact provenance URL.") from None
    if (p.scheme != "https" or not p.hostname or p.username is not None
            or p.password is not None or p.query or p.fragment or "?" in value or "#" in value
            or port not in (None, 443) or not p.path or p.path == "/"):
        raise model.InvalidData("Artifact provenance must be a public HTTPS URL without credentials or query.")
    return value


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise model.InvalidData("Duplicate JSON field.")
        result[key] = value
    return result


def read_json(path, limit=MAX_DESCRIPTOR):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise model.InvalidData("Local JSON document is too large.")
        return json.loads(raw, object_pairs_hook=_unique_pairs)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise model.InvalidData("Local JSON document cannot be read.") from None


@dataclass(frozen=True)
class Artifact:
    sha256: str
    size: int
    source: str
    license: str

    @classmethod
    def parse(cls, raw):
        data = exact(raw, {"sha256", "size", "source", "license"})
        size = model.integer(data["size"], MAX_ARTIFACT)
        if not size:
            raise model.InvalidData("An artifact must have nonzero size.")
        return cls(digest(data["sha256"]), size, source_url(data["source"]),
                   model.text(data["license"], 120))

    def as_dict(self):
        return {"sha256": self.sha256, "size": self.size, "source": self.source,
                "license": self.license}


@dataclass(frozen=True)
class Plugin:
    id: str
    version: str
    artifact: Artifact
    depends_on: tuple

    @classmethod
    def parse(cls, raw):
        data = exact(raw, {"id", "version", "artifact", "dependsOn"})
        dependencies = tuple(plugin_id(x) for x in model.array(data["dependsOn"]))
        if len(dependencies) > MAX_PLUGINS or len(set(dependencies)) != len(dependencies):
            raise model.InvalidData("Invalid or duplicate plugin dependency.")
        return cls(plugin_id(data["id"]), pinned(data["version"]),
                   Artifact.parse(data["artifact"]), dependencies)

    def as_dict(self):
        return {"id": self.id, "version": self.version, "artifact": self.artifact.as_dict(),
                "dependsOn": list(self.depends_on)}


@dataclass(frozen=True)
class Runtime:
    minecraft_version: str
    build: str
    java_major: int
    server: Artifact

    @classmethod
    def parse(cls, raw):
        data = exact(raw, {"type", "minecraftVersion", "build", "javaMajor", "server"})
        if data["type"] != "paper":
            raise model.InvalidData("Only the proposed Paper adapter is understood here.")
        java = model.integer(data["javaMajor"], 99)
        if java < 17:
            raise model.InvalidData("Unsupported Java major version.")
        return cls(pinned(data["minecraftVersion"]), pinned(data["build"]), java,
                   Artifact.parse(data["server"]))

    def as_dict(self):
        return {"type": "paper", "minecraftVersion": self.minecraft_version,
                "build": self.build, "javaMajor": self.java_major, "server": self.server.as_dict()}


@dataclass(frozen=True)
class Crossplay:
    enabled: bool
    geyser_id: str | None
    floodgate_id: str | None

    @classmethod
    def parse(cls, raw, known):
        data = exact(raw, {"enabled", "geyserPluginId", "floodgatePluginId"})
        enabled = model.boolean(data["enabled"])
        if not enabled:
            if data["geyserPluginId"] is not None or data["floodgatePluginId"] is not None:
                raise model.InvalidData("Disabled cross-play must not name bridge plugins.")
            return cls(False, None, None)
        geyser, floodgate = plugin_id(data["geyserPluginId"]), plugin_id(data["floodgatePluginId"])
        if geyser == floodgate or geyser not in known or floodgate not in known:
            raise model.InvalidData("Cross-play requires two explicitly declared bridge plugins.")
        return cls(True, geyser, floodgate)

    def as_dict(self):
        return {"enabled": self.enabled, "geyserPluginId": self.geyser_id,
                "floodgatePluginId": self.floodgate_id}


def dependency_order(plugins):
    by_id = {p.id: p for p in plugins}
    if len(by_id) != len(plugins):
        raise model.InvalidData("Duplicate plugin identifier.")
    for p in plugins:
        if p.id in p.depends_on or set(p.depends_on) - set(by_id):
            raise model.InvalidData("Missing or self-referential plugin dependency.")
    ordered, completed = [], set()
    while len(ordered) < len(plugins):
        ready = sorted(p.id for p in plugins if p.id not in completed
                       and set(p.depends_on) <= completed)
        if not ready:
            raise model.InvalidData("Plugin dependency cycle.")
        for key in ready:
            ordered.append(by_id[key])
            completed.add(key)
    return tuple(ordered)


@dataclass(frozen=True)
class Instance:
    world_id: str
    revision_id: str
    parent_id: str | None
    runtime: Runtime
    plugins: tuple
    crossplay: Crossplay

    @classmethod
    def parse(cls, raw):
        data = exact(raw, {"schemaVersion", "worldId", "revisionId", "parentRevisionId",
                           "runtime", "plugins", "crossplay"})
        if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
            raise model.InvalidData("Unsupported instance schema version.")
        world_id = model.identifier(data["worldId"])
        revision_id = model.identifier(data["revisionId"])
        parent = data["parentRevisionId"]
        if parent is not None:
            parent = model.identifier(parent)
            if parent == revision_id:
                raise model.InvalidData("An instance cannot be its own parent.")
        rows = model.array(data["plugins"])
        if len(rows) > MAX_PLUGINS:
            raise model.InvalidData("Too many plugins.")
        plugins = dependency_order(tuple(Plugin.parse(p) for p in rows))
        runtime = Runtime.parse(data["runtime"])
        crossplay = Crossplay.parse(data["crossplay"], {p.id for p in plugins})
        result = cls(world_id, revision_id, parent, runtime, plugins, crossplay)
        if sum(artifact.size for _, artifact in result.destinations()) > MAX_INSTANCE:
            raise model.InvalidData("Staged instance exceeds its size limit.")
        result.artifacts()  # reject contradictory metadata for the same digest
        return result

    def destinations(self):
        yield "server.jar", self.runtime.server
        for plugin in self.plugins:
            yield f"plugins/{plugin.id}.jar", plugin.artifact

    def artifacts(self):
        unique = {}
        for _, artifact in self.destinations():
            if artifact.sha256 in unique and unique[artifact.sha256].size != artifact.size:
                raise model.InvalidData("Artifact digest has conflicting declared sizes.")
            unique.setdefault(artifact.sha256, artifact)
        return unique

    def as_dict(self):
        return {"schemaVersion": 1, "worldId": self.world_id, "revisionId": self.revision_id,
                "parentRevisionId": self.parent_id, "runtime": self.runtime.as_dict(),
                "plugins": [p.as_dict() for p in self.plugins], "crossplay": self.crossplay.as_dict()}


def load_instance(path):
    return Instance.parse(read_json(path))


def load_approvals(path):
    if path is None:
        return set()
    data = exact(read_json(path), {"schemaVersion", "approvedDigests"})
    if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
        raise model.InvalidData("Unsupported local approval schema.")
    rows = [digest(x) for x in model.array(data["approvedDigests"])]
    if len(rows) != len(set(rows)):
        raise model.InvalidData("Duplicate local approval.")
    return set(rows)


def compare_instances(before, after):
    """Metadata only: exact pinned artifact and dependency changes, no world merge."""
    if before.world_id != after.world_id:
        raise model.InvalidData("Cannot compare descriptors for different worlds.")
    old = {p.id: p for p in before.plugins}
    new = {p.id: p for p in after.plugins}
    plugins = {"added": [], "removed": [], "modified": [], "unchanged": []}
    for key in sorted(old.keys() | new.keys()):
        if key not in old:
            plugins["added"].append({"id": key, "version": new[key].version})
        elif key not in new:
            plugins["removed"].append({"id": key, "version": old[key].version})
        elif old[key] == new[key]:
            plugins["unchanged"].append({"id": key, "version": new[key].version})
        else:
            plugins["modified"].append({
                "id": key, "beforeVersion": old[key].version, "afterVersion": new[key].version,
                "artifactChanged": old[key].artifact.sha256 != new[key].artifact.sha256,
                "dependencyChanged": old[key].depends_on != new[key].depends_on,
                "metadataChanged": old[key].artifact != new[key].artifact,
            })
    return {
        "schemaVersion": 1, "worldId": before.world_id,
        "beforeRevisionId": before.revision_id, "afterRevisionId": after.revision_id,
        "runtimeChanged": before.runtime != after.runtime,
        "crossplayDeclarationChanged": before.crossplay != after.crossplay,
        "plugins": plugins,
        "pluginDataCompared": False,
    }

"""Portable, private Paper revision store.

Experimental local directory transport, not a second multiplayer coordinator.
Every snapshot binds a pinned descriptor, reviewed policy and complete state
file list. Only immutable content is shared; a working tree is never linked
to an object. The HEAD CAS is local and is NOT the engine's remote host lease.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from . import cache, instance, model, state

CHUNK_BYTES = 4 * 1024 * 1024
MAX_FILE = 2 * 1024**3
MAX_REVISION = 16 * 1024**3
MAX_FILES = 50_000
MAX_CHUNKS = 100_000
MAX_MANIFEST = 32 * 1024**2
DEFAULT_STORE_LIMIT = 32 * 1024**3
WORLD_ROOTS = {"world", "world_nether", "world_the_end"}
CONFIG_PATHS = {"bukkit.yml", "spigot.yml", "config/paper-global.yml",
                "config/paper-world-defaults.yml"}
EXCLUDED_WORLD_NAMES = {"session.lock"}
EXECUTABLE_SUFFIXES = (".jar", ".class", ".exe", ".dll", ".so", ".dylib",
                       ".bat", ".cmd", ".sh", ".ps1", ".py")


class RevisionFailure(RuntimeError):
    """Fixed diagnostic; never include private paths or file contents."""


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_bounded(path, limit):
    with cache._regular_reader(path) as (stream, info):
        if info.st_size > limit:
            raise RevisionFailure("Local revision document exceeds its limit.")
        data = stream.read(limit + 1)
        if len(data) != info.st_size or len(data) > limit:
            raise RevisionFailure("Local revision document changed while reading.")
        return data


def decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=model.unique_json_fields)
    except (ValueError, UnicodeError, RecursionError):
        raise RevisionFailure("Invalid local revision document.") from None


def sync_directory(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_write(path, data):
    fd, temp_name = tempfile.mkstemp(prefix=".incoming-", dir=path.parent)
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        sync_directory(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def safe_path(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 512:
        raise model.InvalidData("Invalid portable revision path.")
    parts = tuple(state._segment(part) for part in value.split("/"))
    if len(parts) > 32 or parts[-1].lower().endswith(EXECUTABLE_SUFFIXES):
        raise model.InvalidData("Executable or excessively nested state path.")
    return parts


def _check_path_tree(paths):
    # Reject case collisions on any prefix, and file/directory conflicts.
    spellings, files = {}, set()
    for path in paths:
        parts = safe_path(path)
        key = tuple(p.lower() for p in parts)
        if key in files:
            raise model.InvalidData("Duplicate portable revision path.")
        files.add(key)
        for i in range(1, len(parts) + 1):
            prefix, folded = parts[:i], key[:i]
            previous = spellings.setdefault(folded, prefix)
            if previous != prefix:
                raise model.InvalidData("Case-colliding revision path.")
    for key in files:
        if any(key[:i] in files for i in range(1, len(key))):
            raise model.InvalidData("Revision file conflicts with a directory.")


@dataclass(frozen=True)
class Policy:
    world_roots: tuple
    config_paths: tuple
    plugins: state.Policy

    @classmethod
    def parse(cls, raw, descriptor):
        data = instance.exact(raw, {"schemaVersion", "worldRoots", "configPaths", "pluginState"})
        if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
            raise model.InvalidData("Unsupported portable policy version.")
        roots = model.array(data["worldRoots"])
        configs = model.array(data["configPaths"])
        if (any(not isinstance(p, str) or p not in WORLD_ROOTS for p in roots)
                or set(roots) != WORLD_ROOTS or len(set(roots)) != len(roots)
                or any(not isinstance(p, str) or p not in CONFIG_PATHS for p in configs)
                or len(set(configs)) != len(configs)):
            raise model.InvalidData("Unsupported or duplicate world/config path.")
        return cls(tuple(sorted(roots)), tuple(sorted(configs)),
                   state.Policy.parse(data["pluginState"], descriptor))

    def as_dict(self):
        return {"schemaVersion": 1, "worldRoots": list(self.world_roots),
                "configPaths": list(self.config_paths),
                "pluginState": {"schemaVersion": 1, "worldId": self.plugins.world_id,
                                "entries": [entry.as_dict() for entry in self.plugins.entries]}}

    @property
    def digest(self):
        return sha(canonical(self.as_dict()))

    def plugin_paths(self):
        return {"/".join(("plugins", e.directory, *e.relative)): e
                for e in self.plugins.entries}

    def kind_for(self, path, plugin_paths=None):
        parts = safe_path(path)
        if parts[0] in self.world_roots and len(parts) >= 2:
            if parts[-1].lower() in EXCLUDED_WORLD_NAMES:
                raise model.InvalidData("Transient world lock cannot be synchronized.")
            return "world"
        if path in self.config_paths:
            return "configuration"
        entry = (self.plugin_paths() if plugin_paths is None else plugin_paths).get(path)
        if entry is not None:
            return entry.kind
        raise model.InvalidData("State file not covered by the reviewed policy.")


@dataclass(frozen=True)
class File:
    path: str
    size: int
    sha256: str
    chunks: tuple

    @classmethod
    def parse(cls, raw):
        data = instance.exact(raw, {"path", "size", "sha256", "chunks"})
        safe_path(data["path"])
        size = model.integer(data["size"], MAX_FILE)
        chunks = model.array(data["chunks"])
        expected = (size + CHUNK_BYTES - 1) // CHUNK_BYTES
        if len(chunks) != expected:
            raise model.InvalidData("Incorrect revision chunk count.")
        return cls(data["path"], size, instance.digest(data["sha256"]),
                   tuple(instance.digest(value) for value in chunks))

    def as_dict(self):
        return {"path": self.path, "size": self.size, "sha256": self.sha256,
                "chunks": list(self.chunks)}

    def objects(self):
        for i, digest in enumerate(self.chunks):
            yield digest, min(CHUNK_BYTES, self.size - i * CHUNK_BYTES)


@dataclass(frozen=True)
class Revision:
    descriptor: instance.Instance
    policy: Policy
    parent: str | None
    files: tuple

    @classmethod
    def parse(cls, raw):
        data = instance.exact(raw, {"schemaVersion", "descriptor", "policy",
                                   "parentManifest", "files"})
        if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
            raise model.InvalidData("Unsupported portable revision version.")
        descriptor = instance.Instance.parse(data["descriptor"])
        policy = Policy.parse(data["policy"], descriptor)
        parent = data["parentManifest"]
        if parent is not None:
            parent = instance.digest(parent)
        if (parent is None) != (descriptor.parent_id is None):
            raise model.InvalidData("Manifest and descriptor parent presence differ.")
        rows = data["files"]
        if not isinstance(rows, list) or len(rows) > MAX_FILES:
            raise model.InvalidData("Unsupported portable file count.")
        files = tuple(sorted((File.parse(row) for row in rows), key=lambda f: f.path))
        _check_path_tree(f.path for f in files)
        plugin_paths = policy.plugin_paths()
        for entry in plugin_paths.values():
            if entry.directory.lower().endswith(".jar"):
                raise model.InvalidData("Plugin data directory collides with an executable path.")
        for file in files:
            policy.kind_for(file.path, plugin_paths)
            if policy.kind_for(file.path, plugin_paths) != "sqlite" and file.path.lower().endswith((".db", ".sqlite", ".sqlite3", "-wal", "-shm", "-journal")):
                raise model.InvalidData("Database state must be explicitly classified.")
            if not file.chunks and file.sha256 != sha(b""):
                raise model.InvalidData("Incorrect empty file digest.")
        if "world" in policy.world_roots and not any(
                f.path == "world/level.dat" and f.size > 0 for f in files):
            raise model.InvalidData("Primary world level.dat is required.")
        if sum(f.size for f in files) > MAX_REVISION or sum(len(f.chunks) for f in files) > MAX_CHUNKS:
            raise model.InvalidData("Portable revision exceeds size or object limits.")
        result = cls(descriptor, policy, parent, files)
        result.objects()
        return result

    def as_dict(self):
        return {"schemaVersion": 1, "descriptor": self.descriptor.as_dict(),
                "policy": self.policy.as_dict(), "parentManifest": self.parent,
                "files": [file.as_dict() for file in self.files]}

    @property
    def manifest_id(self):
        return sha(canonical(self.as_dict()))

    def objects(self):
        result = {}
        for file in self.files:
            for digest, size in file.objects():
                if result.setdefault(digest, size) != size:
                    raise model.InvalidData("One chunk digest has contradictory lengths.")
        return result


def _selected_files(root, policy):
    root = Path(root)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise RevisionFailure("Instance root must be a real directory.")
    result = {}

    def add(relative, path, kind):
        if len(result) >= MAX_FILES:
            raise RevisionFailure("Portable file limit exceeded.")
        safe_path(relative)
        if relative in result:
            raise RevisionFailure("Duplicate selected file.")
        result[relative] = (path, kind)

    def visit(path, relative, depth=0):
        if depth > 30:
            raise RevisionFailure("World directory is too deeply nested.")
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise RevisionFailure("World root or directory is not a real directory.")
        for item in sorted(path.iterdir(), key=lambda p: p.name):
            mode = item.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise RevisionFailure("World contains a symlink or special file.")
            if item.name.lower() in EXCLUDED_WORLD_NAMES:
                if not stat.S_ISREG(mode):
                    raise RevisionFailure("Unexpected transient directory.")
                continue
            key = relative + "/" + item.name
            safe_path(key)
            if stat.S_ISDIR(mode):
                visit(item, key, depth + 1)
            else:
                add(key, item, "world")

    for name in policy.world_roots:
        try:
            (root / name).lstat()
        except FileNotFoundError:
            if name == "world":
                raise RevisionFailure("Primary world directory is missing.") from None
            continue
        visit(root / name, name)

    for relative in policy.config_paths:
        parts = safe_path(relative)
        current = root
        for i, part in enumerate(parts):
            current = current / part
            try:
                mode = current.lstat().st_mode
            except FileNotFoundError:
                break
            if i == len(parts) - 1:
                if not stat.S_ISREG(mode):
                    raise RevisionFailure("Configuration path is not a regular file.")
                add(relative, current, "configuration")
            elif not stat.S_ISDIR(mode):
                raise RevisionFailure("Configuration path contains a symlink or non-directory.")
    for relative, entry in policy.plugin_paths().items():
        path = state._file_path(root, entry)
        if path is not None:
            add(relative, path, entry.kind)
    _check_path_tree(result)
    return result


class Store:
    """A private, per-world directory. No automatic GC or distributed lock."""

    def __init__(self, root, world_id, limit=DEFAULT_STORE_LIMIT):
        self.root = Path(root)
        self.world_id = model.identifier(world_id)
        self.limit = model.integer(limit, 128 * 1024**3)
        if not self.limit:
            raise RevisionFailure("Store limit must be positive.")
        cache._private_directory(self.root, create=True)
        self.objects_dir = self.root / "objects"
        self.revisions_dir = self.root / "revisions"
        with self.lock():
            cache._private_directory(self.objects_dir, create=True)
            cache._private_directory(self.revisions_dir, create=True)
            identity = self.root / "world.json"
            expected = canonical({"schemaVersion": 1, "worldId": self.world_id})
            try:
                found = read_bounded(identity, 1024)
            except FileNotFoundError:
                if any(self.objects_dir.iterdir()) or any(self.revisions_dir.iterdir()) or (self.root / "HEAD").exists():
                    raise RevisionFailure("Unidentified nonempty revision store.") from None
                atomic_write(identity, expected)
            else:
                if found != expected:
                    raise RevisionFailure("Revision store belongs to a different world.")

    @contextmanager
    def lock(self):
        lock = self.root / ".writer-lock"
        try:
            lock.mkdir(mode=0o700)
        except FileExistsError:
            raise RevisionFailure("Revision store writer is busy or requires explicit recovery.") from None
        try:
            yield
        finally:
            lock.rmdir()

    def used_bytes(self):
        total = 0
        for directory in (self.objects_dir, self.revisions_dir):
            for item in directory.iterdir():
                info = item.lstat()
                if not stat.S_ISREG(info.st_mode):
                    raise RevisionFailure("Unexpected object in private revision store.")
                if not (instance.SHA256.fullmatch(item.name) or item.name.startswith(".incoming-")):
                    raise RevisionFailure("Unexpected filename in private revision store.")
                total += info.st_size
        return total

    def object_bytes(self, digest, size):
        digest = instance.digest(digest)
        size = model.integer(size, CHUNK_BYTES)
        if not size:
            raise RevisionFailure("Empty chunks are not stored.")
        data = read_bounded(self.objects_dir / digest, size)
        if len(data) != size or sha(data) != digest:
            raise RevisionFailure("Revision object is corrupt.")
        return data

    def _put_chunk(self, digest, data, remaining):
        if sha(data) != digest or not 0 < len(data) <= CHUNK_BYTES:
            raise RevisionFailure("Invalid chunk bytes.")
        try:
            self.object_bytes(digest, len(data))
            return 0
        except FileNotFoundError:
            pass
        if len(data) > remaining:
            raise RevisionFailure("Private revision store quota exceeded.")
        atomic_write(self.objects_dir / digest, data)
        return len(data)

    def get(self, manifest_id):
        manifest_id = instance.digest(manifest_id)
        raw = read_bounded(self.revisions_dir / manifest_id, MAX_MANIFEST)
        if sha(raw) != manifest_id:
            raise RevisionFailure("Stored manifest digest mismatch.")
        revision = Revision.parse(decode(raw))
        if revision.manifest_id != manifest_id or revision.descriptor.world_id != self.world_id:
            raise RevisionFailure("Stored manifest identity mismatch.")
        return revision

    def head(self):
        try:
            raw = read_bounded(self.root / "HEAD", 64)
        except FileNotFoundError:
            return None
        try:
            result = instance.digest(raw.decode("ascii"))
        except (UnicodeError, ValueError):
            raise RevisionFailure("Invalid local HEAD.") from None
        self.get(result)
        return result

    def _save_manifest(self, revision, remaining):
        raw = canonical(revision.as_dict())
        if len(raw) > MAX_MANIFEST:
            raise RevisionFailure("Portable manifest exceeds its limit.")
        digest = sha(raw)
        try:
            existing = self.get(digest)
            if existing != revision:
                raise RevisionFailure("Stored revision differs from candidate.")
            return digest
        except FileNotFoundError:
            pass
        if len(raw) > remaining:
            raise RevisionFailure("Private revision store quota exceeded.")
        atomic_write(self.revisions_dir / digest, raw)
        return digest

    def _read_file(self, file, output=None):
        digest = hashlib.sha256()
        length = 0
        for key, size in file.objects():
            data = self.object_bytes(key, size)
            digest.update(data)
            length += len(data)
            if output is not None:
                output.write(data)
        if length != file.size or digest.hexdigest() != file.sha256:
            raise RevisionFailure("Reassembled file does not match manifest.")

    def verify(self, revision):
        if revision.descriptor.world_id != self.world_id:
            raise RevisionFailure("Cross-world revision rejected.")
        for file in revision.files:
            self._read_file(file)

    def capture(self, root, descriptor, policy, parent, *, reviewed_offline=False):
        if reviewed_offline is not True:
            raise RevisionFailure("Confirm an offline instance and review of all selected state.")
        if descriptor.world_id != self.world_id or policy.plugins.world_id != self.world_id:
            raise RevisionFailure("Cross-world capture rejected.")
        root = Path(root)
        from .runtime import capture_allowed
        if not capture_allowed(root):
            raise RevisionFailure("Working instance has an unresolved runtime recovery marker.")
        if not stat.S_ISDIR(root.lstat().st_mode):
            raise RevisionFailure("Instance root must be a real directory.")
        if self.root.resolve().is_relative_to(root.resolve()) or root.resolve().is_relative_to(self.root.resolve()):
            raise RevisionFailure("Store and working instance must be separate.")
        with self.lock():
            # Parent need not be HEAD at capture time; publication checks CAS.
            previous = self.get(parent) if parent is not None else None
            if descriptor.parent_id != (previous.descriptor.revision_id if previous else None):
                raise RevisionFailure("Descriptor parent does not match manifest parent.")
            if previous and descriptor.revision_id == previous.descriptor.revision_id:
                raise RevisionFailure("A new revision identifier is required.")
            # This preview captures state of exactly the pinned artifacts.
            for relative, artifact in descriptor.destinations():
                parts = relative.split("/")
                if len(parts) == 2 and not stat.S_ISDIR((root / parts[0]).lstat().st_mode):
                    raise RevisionFailure("Artifact parent must be a real directory.")
                cache.verified_copy(root / relative, artifact)
            selected = _selected_files(root, policy)
            remaining = max(0, self.limit - self.used_bytes())
            files, total, chunks_count, stored = [], 0, 0, 0
            for relative, (path, kind) in sorted(selected.items()):
                if kind == "sqlite":
                    state._sqlite_sidecars(path)
                elif path.name.lower().endswith((".db", ".sqlite", ".sqlite3", "-wal", "-shm", "-journal")):
                    raise RevisionFailure("Database files require an explicit closed-state policy.")
                digest, chunks, count = hashlib.sha256(), [], 0
                with cache._regular_reader(path) as (stream, info):
                    if info.st_size > min(MAX_FILE, MAX_REVISION - total):
                        raise RevisionFailure("Portable state size exceeds limit.")
                    if kind == "sqlite":
                        if stream.read(16) != b"SQLite format 3\x00":
                            raise RevisionFailure("Invalid SQLite file header.")
                        stream.seek(0)
                    while True:
                        block = stream.read(CHUNK_BYTES)
                        if not block:
                            break
                        count += len(block)
                        chunks_count += 1
                        if count > info.st_size or chunks_count > MAX_CHUNKS:
                            raise RevisionFailure("State changed or chunk count exceeds limit.")
                        digest.update(block)
                        key = sha(block)
                        written = self._put_chunk(key, block, remaining)
                        remaining -= written
                        stored += written
                        chunks.append(key)
                    final = path.lstat()
                    if (not stat.S_ISREG(final.st_mode) or not os.path.samestat(info, final)
                            or final.st_size != info.st_size or final.st_mtime_ns != info.st_mtime_ns
                            or count != info.st_size):
                        raise RevisionFailure("State changed during capture; stop server and retry.")
                if kind == "sqlite":
                    state._sqlite_sidecars(path)
                total += count
                files.append(File(relative, count, digest.hexdigest(), tuple(chunks)))
            if _selected_files(root, policy).keys() != selected.keys():
                raise RevisionFailure("Selected file set changed during capture.")
            revision = Revision.parse(Revision(descriptor, policy, parent, tuple(files)).as_dict())
            self.verify(revision)
            mid = self._save_manifest(revision, remaining)
            return {"manifestId": mid, "files": len(files), "logicalBytes": total,
                    "newObjectBytes": stored, "headChanged": False}

    def publish(self, manifest_id, expected_head):
        """Local compare-and-swap only. Never changes the multiplayer engine."""
        with self.lock():
            current = self.head()
            if current != expected_head:
                raise RevisionFailure("Local HEAD changed; reconcile instead of overwriting.")
            candidate = self.get(manifest_id)
            if current == manifest_id:
                return current
            if candidate.parent != current:
                raise RevisionFailure("Candidate is not a direct child of local HEAD.")
            previous = self.get(current) if current else None
            if candidate.descriptor.parent_id != (previous.descriptor.revision_id if previous else None):
                raise RevisionFailure("Descriptor lineage mismatch.")
            if previous and candidate.descriptor.revision_id == previous.descriptor.revision_id:
                raise RevisionFailure("Duplicate revision identifier.")
            self.verify(candidate)
            atomic_write(self.root / "HEAD", manifest_id.encode("ascii"))
            return manifest_id

    def plan(self, revision):
        if revision.descriptor.world_id != self.world_id:
            raise RevisionFailure("Cross-world plan rejected.")
        missing, present, invalid = [], [], []
        for key, size in sorted(revision.objects().items()):
            row = {"sha256": key, "size": size}
            try:
                self.object_bytes(key, size)
                present.append(row)
            except FileNotFoundError:
                missing.append(row)
            except (RevisionFailure, cache.CacheFailure, OSError):
                invalid.append(row)
        return {"manifestId": revision.manifest_id, "missing": missing, "present": present,
                "invalid": invalid, "missingBytes": sum(r["size"] for r in missing),
                "reusedBytes": sum(r["size"] for r in present)}

    def import_from(self, source, manifest_id, *, approved_policy):
        if (source.world_id != self.world_id or source.root.resolve() == self.root.resolve()
                or source.root.resolve().is_relative_to(self.root.resolve())
                or self.root.resolve().is_relative_to(source.root.resolve())):
            raise RevisionFailure("Source and destination must be separate stores of the same world.")
        revision = source.get(manifest_id)
        if revision.policy.digest != instance.digest(approved_policy):
            raise RevisionFailure("Incoming state policy is not locally approved.")
        with self.lock():
            remaining = max(0, self.limit - self.used_bytes())
            plan = self.plan(revision)
            if plan["invalid"]:
                raise RevisionFailure("Destination contains corrupt objects; repair explicitly.")
            transferred = 0
            for row in plan["missing"]:
                data = source.object_bytes(row["sha256"], row["size"])
                written = self._put_chunk(row["sha256"], data, remaining)
                remaining -= written
                transferred += written
            self.verify(revision)
            self._save_manifest(revision, remaining)
            return {"manifestId": manifest_id, "transferredObjectBytes": transferred,
                    "reusedObjectBytes": plan["reusedBytes"], "headChanged": False}

    def stage(self, manifest_id, artifact_cache, approvals, approved_policy, destination):
        revision = self.get(manifest_id)
        if revision.policy.digest != instance.digest(approved_policy):
            raise RevisionFailure("State policy is not locally approved.")
        if not artifact_cache.plan(revision.descriptor, approvals)["canStage"]:
            raise RevisionFailure("All executable artifacts require local approval and verification.")
        self.verify(revision)
        dest = Path(destination)
        for protected in (self.root, artifact_cache.root):
            if dest.resolve().is_relative_to(protected.resolve()) or protected.resolve().is_relative_to(dest.resolve()):
                raise RevisionFailure("Working directory must be separate from both stores.")
        dest.mkdir(mode=0o700)
        marker = dest / ".incomplete"
        atomic_write(marker, b"Portable revision materialization incomplete.\n")
        (dest / "plugins").mkdir(mode=0o700)
        for relative, artifact in revision.descriptor.destinations():
            with (dest / relative).open("xb") as stream:
                cache.verified_copy(artifact_cache._path(artifact.sha256), artifact, stream)
                stream.flush()
                os.fsync(stream.fileno())
        for file in revision.files:
            target = dest.joinpath(*safe_path(file.path))
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with target.open("xb") as stream:
                self._read_file(file, stream)
                stream.flush()
                os.fsync(stream.fileno())
        receipt = {"schemaVersion": 1, "manifestId": manifest_id, "worldId": self.world_id,
                   "revisionId": revision.descriptor.revision_id, "policyDigest": revision.policy.digest,
                   "verifiedStateFiles": len(revision.files), "launchReady": False}
        atomic_write(dest / "portable-receipt.json", canonical(receipt))
        marker.unlink()
        sync_directory(dest)
        return receipt

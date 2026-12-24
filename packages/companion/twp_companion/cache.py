"""Local verified JAR cache and non-runnable staging prototype.

The operator selects a trusted private directory. This is not a sandbox and
does not fetch, extract or run code. A hash verifies bytes, not provenance.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

from . import instance

CHUNK = 1024 * 1024
DEFAULT_LIMIT = 4 * 1024 * 1024 * 1024


class CacheFailure(RuntimeError):
    """Fixed local error; do not expose private paths."""


def _private_directory(path, *, create=False):
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    try:
        info = path.lstat()
    except OSError:
        raise CacheFailure("Private cache directory is unavailable.") from None
    if not stat.S_ISDIR(info.st_mode):
        raise CacheFailure("Expected a real directory, not a symlink.")
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise CacheFailure("Cache directory must be private and owned by the operator.")


@contextmanager
def _regular_reader(path):
    # Avoid following a symlink, directory or device. O_NOFOLLOW is supported
    # on POSIX; lstat/fstat also reject a replaced file on other platforms.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise CacheFailure("Expected a regular artifact file.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
            raise CacheFailure("Artifact changed before opening.")
        yield stream, opened


def verified_copy(path, artifact, output=None):
    """Verify exact bytes and size while streaming; no archive extraction."""
    hasher, count = hashlib.sha256(), 0
    with _regular_reader(Path(path)) as (stream, info):
        if info.st_size != artifact.size:
            raise CacheFailure("Artifact size does not match the descriptor.")
        while True:
            block = stream.read(min(CHUNK, artifact.size - count + 1))
            if not block:
                break
            count += len(block)
            if count > artifact.size:
                raise CacheFailure("Artifact exceeds declared size.")
            hasher.update(block)
            if output is not None:
                output.write(block)
        final = os.fstat(stream.fileno())
        if (final.st_size != info.st_size or final.st_mtime_ns != info.st_mtime_ns
                or count != artifact.size or hasher.hexdigest() != artifact.sha256):
            raise CacheFailure("Artifact hash or size verification failed.")


class Cache:
    def __init__(self, root, limit=DEFAULT_LIMIT):
        if type(limit) is not int or not 1 <= limit <= 64 * 1024**3:
            raise CacheFailure("Invalid local cache limit.")
        self.root = Path(root)
        self.limit = limit
        try:
            _private_directory(self.root, create=True)
        except OSError:
            raise CacheFailure("Cannot create private cache directory.") from None

    def _path(self, digest):
        return self.root / instance.digest(digest)

    @contextmanager
    def _lock(self):
        # Serialize cache writers. A crash leaves a lock requiring explicit
        # operator recovery; never assume a stale lock is safe to remove.
        lock = self.root / ".writer-lock"
        try:
            lock.mkdir(mode=0o700)
        except FileExistsError:
            raise CacheFailure("Cache writer is busy or needs crash recovery.") from None
        try:
            yield
        finally:
            lock.rmdir()

    def used_bytes(self):
        total = 0
        for item in self.root.iterdir():
            if item.name == ".writer-lock":
                if not stat.S_ISDIR(item.lstat().st_mode):
                    raise CacheFailure("Invalid cache writer lock.")
                continue
            if (not instance.SHA256.fullmatch(item.name)
                    and not item.name.startswith(".incoming-")):
                raise CacheFailure("Unexpected file in dedicated cache directory.")
            info = item.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise CacheFailure("Invalid object in cache directory.")
            total += info.st_size
        return total

    def status(self, artifact):
        try:
            verified_copy(self._path(artifact.sha256), artifact)
            return "verified"
        except FileNotFoundError:
            return "missing"
        except (CacheFailure, OSError):
            return "invalid"

    def add(self, source, artifact):
        target = self._path(artifact.sha256)
        with self._lock():
            # Check directory shape and peak usage, including a previous bad
            # copy and any interrupted incoming file. No automatic eviction.
            used = self.used_bytes()
            if self.status(artifact) == "verified":
                return "reused"
            if used + artifact.size > self.limit:
                raise CacheFailure("Cache size limit reached; no artifact was written.")
            fd, temporary = tempfile.mkstemp(prefix=".incoming-", dir=self.root)
            temp = Path(temporary)
            try:
                with os.fdopen(fd, "wb") as stream:
                    verified_copy(source, artifact, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                # Only a complete verified temporary object becomes visible.
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
            return "stored"

    def plan(self, descriptor, approvals):
        rows = []
        verified = missing = invalid = unapproved = 0
        missing_bytes = 0
        for digest, artifact in sorted(descriptor.artifacts().items()):
            status = self.status(artifact)
            approved = digest in approvals
            if status == "verified":
                verified += 1
            elif status == "missing":
                missing += 1
                missing_bytes += artifact.size
            else:
                invalid += 1
                missing_bytes += artifact.size
            if not approved:
                unapproved += 1
            rows.append({"sha256": digest, "size": artifact.size, "status": status, "approved": approved})
        return {
            "schemaVersion": 1, "worldId": descriptor.world_id, "revisionId": descriptor.revision_id,
            "uniqueArtifacts": len(rows), "verifiedArtifacts": verified, "missingArtifacts": missing,
            "invalidArtifacts": invalid, "unapprovedArtifacts": unapproved,
            "missingLogicalBytes": missing_bytes,
            "stagedLogicalBytes": sum(a.size for _, a in descriptor.destinations()),
            "cacheUsedBytes": self.used_bytes(), "cacheLimitBytes": self.limit,
            "canStage": missing == invalid == unapproved == 0,
            "launchReady": False, "artifacts": rows,
        }

    def stage(self, descriptor, approvals, destination):
        """Create a fresh artifact-only directory. Never start a server.

        Failed or interrupted staging leaves an explicit incomplete marker;
        do not remove or reuse it automatically. User data is never deleted.
        """
        plan = self.plan(descriptor, approvals)
        if not plan["canStage"]:
            raise CacheFailure("All required artifacts must be verified and locally approved before staging.")
        destination = Path(destination)
        if destination.resolve().is_relative_to(self.root.resolve()):
            raise CacheFailure("Stage outside the cache directory.")
        try:
            destination.mkdir(mode=0o700)
        except FileExistsError:
            raise CacheFailure("Stage destination already exists; choose a fresh directory.") from None
        marker = destination / ".incomplete"
        with marker.open("x", encoding="utf-8") as stream:
            stream.write("Artifact staging incomplete. Do not start a server.\n")
        (destination / "plugins").mkdir(mode=0o700)
        for relative, artifact in descriptor.destinations():
            # All paths come from fixed names and validated portable IDs.
            target = destination / relative
            with target.open("xb") as stream:
                verified_copy(self._path(artifact.sha256), artifact, stream)
                stream.flush()
                os.fsync(stream.fileno())
        receipt = {"schemaVersion": 1, "descriptor": descriptor.as_dict(),
                   "stagedArtifactCount": len(list(descriptor.destinations())),
                   "launchReady": False, "worldAndPluginStatePresent": False}
        with (destination / "stage-receipt.json").open("x", encoding="utf-8") as stream:
            json.dump(receipt, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        marker.unlink()
        return receipt

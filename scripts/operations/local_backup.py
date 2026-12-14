#!/usr/bin/env python3
"""Offline full backup for the standalone Two Weeks Phase Docker server.

The server and this tool use the same exclusive flock on the data volume.
Never use these commands against the private managed R2 edition. No remote
operations, automatic deletion, or overwrite of an existing restore target.
Run as the server's data owner on a trusted Linux filesystem.
"""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import tempfile

DB = "twoweeksphase.db"
KEYS = ("master.key", "signing.secret")
LOCK = ".twp-storage.lock"
MANIFEST = "manifest.json"
FORMAT = 1
CHUNK = 1024 * 1024
MAX_MANIFEST = 64 * CHUNK
MAX_FILES = 500_000
KEY_PART = re.compile(r"[A-Za-z0-9._-]+", re.ASCII)


def fail(message):
    raise ValueError(message)


def directory(path):
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        fail("Expected an existing, nonsymlink directory")
    return path.resolve()


def regular(path):
    if path.is_symlink() or not path.is_file():
        fail("Missing or nonregular backup input: " + path.name)


@contextmanager
def reader(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            fail("Expected a regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def digest(path):
    h = hashlib.sha256()
    size = 0
    with reader(path) as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            h.update(chunk)
            size += len(chunk)
    return {"size": size, "sha256": h.hexdigest()}


def copy_file(source, destination):
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with reader(source) as stream:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(stream, out, CHUNK)
            out.flush()
            os.fsync(out.fileno())


@contextmanager
def offline(data):
    # The lock must already exist, proving this installation uses the new
    # startup wrapper. An older image must be upgraded before backup.
    regular(data / LOCK)
    fd = os.open(data / LOCK, os.O_RDWR | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            fail("Invalid storage lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fail("Server is running or another operation owns the storage lock")
        yield
    finally:
        os.close(fd)


def valid_blob_key(key):
    if not isinstance(key, str) or not key or len(key) > 900:
        return False
    return all(
        part not in ("", ".", "..")
        and not part.endswith(".ctype")
        and not part.startswith(".twp-tmp-")
        and KEY_PART.fullmatch(part)
        for part in key.split("/")
    )


def valid_member(name):
    if name in (DB, *KEYS):
        return True
    if not isinstance(name, str) or not name.startswith("blobs/"):
        return False
    key = name[6:]
    if key.endswith(".ctype"):
        key = key[:-6]
    return valid_blob_key(key)


def blob_inventory(root, allow_temps=False):
    if root.is_symlink() or not root.is_dir():
        fail("Missing or invalid blobs directory")
    result = {}
    ignored = 0
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            path = Path(base) / name
            if path.is_symlink() or not path.is_dir():
                fail("Nonregular blob directory")
            if not valid_blob_key(path.relative_to(root).as_posix()):
                fail("Invalid blob directory key")
        for name in files:
            path = Path(base) / name
            regular(path)
            if name.startswith(".twp-tmp-") and allow_temps:
                ignored += 1
                continue
            member = "blobs/" + path.relative_to(root).as_posix()
            if not valid_member(member):
                fail("Invalid blob path")
            if len(result) >= MAX_FILES:
                fail("Blob count exceeds backup tool limit")
            result[member] = path
    # A missing type sidecar is permitted by the runtime; an orphaned type
    # sidecar is not a world object and must be investigated, not silently used.
    for member in result:
        if member.endswith(".ctype") and member[:-6] not in result:
            fail("Orphaned content-type sidecar in blob directory")
    return result, ignored


def check_db(path, members):
    regular(path)
    for suffix in ("-wal", "-shm", "-journal"):
        extra = Path(str(path) + suffix)
        if extra.exists() or extra.is_symlink():
            fail("Unexpected sidecar in sealed database")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            fail("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            fail("SQLite foreign key check failed")
        # Refuse the managed edition or a foreign legacy installation.
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "managed_groups" in tables:
            fail("Managed cloud database is not a standalone backup source")
        if db.execute("SELECT 1 FROM worlds WHERE storage_provider!='r2' OR storage_account_id IS NOT NULL LIMIT 1").fetchone():
            fail("Database contains nonlocal world bindings")
        # The full directory is copied, not just this index. These checks cover
        # durable SQL references, not decoding all pack/manifest formats.
        statements = (
            "SELECT manifest_storage_key FROM snapshots WHERE manifest_storage_key IS NOT NULL",
            "SELECT custom_icon_storage_key FROM worlds WHERE deleted_at IS NULL AND custom_icon_storage_key IS NOT NULL",
            "SELECT storage_key FROM snapshot_files",
            "SELECT storage_key FROM snapshot_packs",
            """SELECT json_extract(p.value,'$.storageKey') FROM snapshots s,
               json_each(COALESCE(s.packs_json,'[]')) p
               WHERE json_extract(p.value,'$.storageKey') IS NOT NULL""",
            """SELECT json_extract(step.value,'$.storageKey') FROM snapshots s,
               json_each(COALESCE(s.packs_json,'[]')) p,
               json_each(COALESCE(json_extract(p.value,'$.chainSteps'),'[]')) step
               WHERE json_extract(step.value,'$.storageKey') IS NOT NULL""",
        )
        references = set()
        for statement in statements:
            for (key,) in db.execute(statement):
                if not valid_blob_key(key):
                    fail("Database references an invalid object key")
                references.add("blobs/" + key)
        if references.difference(members):
            fail("Referenced blob missing from full backup")
        return len(references)


def copy_database(source, destination):
    regular(source)
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst, pages=128, sleep=.05)
            if dst.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() != "delete":
                fail("Cannot seal SQLite backup")
    with reader(destination) as stream:
        os.fsync(stream.fileno())


def target_path(source, target):
    target = Path(target)
    if target.exists() or target.is_symlink():
        fail("Destination must not exist")
    target = target.resolve(strict=False)
    if target == source or source in target.parents:
        fail("Destination must be outside the source directory")
    if target.parent.is_symlink() or not target.parent.is_dir():
        fail("Destination parent must exist")
    return target


def publish(target, build):
    # Reserve the exact destination, preventing concurrent overwrite.
    # A crashed process can leave an incomplete directory; verify rejects it.
    target.mkdir(mode=0o700)
    try:
        build(target)
        for base, _, _ in os.walk(target, topdown=False):
            sync_dir(Path(base))
        sync_dir(target.parent)
    except BaseException:
        shutil.rmtree(target)
        raise


def write_manifest(path, document):
    raw = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    if len(raw) > MAX_MANIFEST:
        fail("Backup manifest too large")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def load_manifest(root):
    with reader(root / MANIFEST) as stream:
        raw = stream.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        fail("Backup manifest too large")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                fail("Duplicate manifest key")
            result[key] = value
        return result
    doc = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(doc, dict) or type(doc.get("format")) is not int or doc["format"] != FORMAT:
        fail("Unknown backup format")
    if doc.get("scope") != "standalone_full" or not isinstance(doc.get("files"), dict):
        fail("Invalid backup scope")
    files = doc["files"]
    if len(files) > MAX_FILES + 3 or not set((DB, *KEYS)).issubset(files):
        fail("Invalid manifest file count or missing keys")
    for name, info in files.items():
        if not valid_member(name) or not isinstance(info, dict) or set(info) != {"size", "sha256"}:
            fail("Invalid backup member")
        if type(info["size"]) is not int or info["size"] < 0:
            fail("Invalid member size")
        if not isinstance(info["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", info["sha256"]):
            fail("Invalid member hash")
    return doc


def verify(source):
    root = directory(source)
    document = load_manifest(root)
    actual, _ = blob_inventory(root / "blobs")
    for name in (DB, *KEYS):
        regular(root / name)
        actual[name] = root / name
    if {p.name for p in root.iterdir()} != {DB, *KEYS, "blobs", MANIFEST}:
        fail("Unexpected top-level backup content")
    if set(actual) != set(document["files"]):
        fail("Manifest and backup inventory disagree")
    for name, path in actual.items():
        if digest(path) != document["files"][name]:
            fail("Backup checksum mismatch")
    if any(document["files"][key]["size"] == 0 for key in KEYS):
        fail("Empty server key")
    check_db(root / DB, actual)
    return document


def backup(source, destination):
    data = directory(source)
    target = target_path(data, destination)
    with offline(data):
        for key in KEYS:
            regular(data / key)
            if (data / key).stat().st_size == 0:
                fail("Empty server key")
        if (data / "sharedworld.db").exists() or (data / ".twp-storage-maintenance").exists():
            fail("Foreign or maintenance-fenced data volume")
        blobs, ignored = blob_inventory(data / "blobs", allow_temps=True)

        def build(root):
            (root / "blobs").mkdir(mode=0o700)
            copy_database(data / DB, root / DB)
            for name in KEYS:
                copy_file(data / name, root / name)
            for name, path in blobs.items():
                copy_file(path, root / name)
            files = {name: digest(root / name) for name in (DB, *KEYS, *blobs)}
            referenced = check_db(root / DB, files)
            write_manifest(root / MANIFEST, {
                "format": FORMAT,
                "scope": "standalone_full",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "files": files,
                "referenced_objects": referenced,
                "ignored_incomplete_uploads": ignored,
            })
            verify(root)

        publish(target, build)


def restore(source, destination):
    root = directory(source)
    doc = verify(root)
    target = target_path(root, destination)

    def build(data):
        (data / "blobs").mkdir(mode=0o700)
        for name, info in doc["files"].items():
            copy_file(root / name, data / name)
            if digest(data / name) != info:
                fail("Restored file hash mismatch")
        check_db(data / DB, doc["files"])
        # The restored volume starts with a new lock inode.
        fd = os.open(data / LOCK, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.fsync(fd)
        os.close(fd)

    publish(target, build)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("backup", "restore"):
        p = sub.add_parser(action)
        p.add_argument("source")
        p.add_argument("destination")
    p = sub.add_parser("verify")
    p.add_argument("source")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "backup":
            backup(args.source, args.destination)
        elif args.action == "restore":
            restore(args.source, args.destination)
        else:
            verify(args.source)
    except (ValueError, OSError, sqlite3.Error) as exc:
        # Never print absolute paths or secret contents to shared logs.
        parser.exit(1, "Operation failed: " + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__) + "\n")
    print("OK: " + args.action + " (standalone database, keys and complete local blob inventory)")


if __name__ == "__main__":
    main()

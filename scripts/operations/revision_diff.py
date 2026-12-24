#!/usr/bin/env python3
"""Offline, read-only comparison of two v1 snapshot member manifests.

Documents have no world/revision identity. Supply only authorized documents
from the same world. Counts describe logical file changes, not wire bytes.
"""
import argparse
import json
import re
import sys
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024
MAX_FILES = 500_000
DIGEST = re.compile(r"[0-9a-f]{64}")


def _members(document):
    if (not isinstance(document, dict)
            or type(document.get("formatVersion")) is not int
            or document["formatVersion"] != 1
            or not isinstance(document.get("packs"), list)):
        raise ValueError("unsupported manifest format")
    entries = {}
    seen_packs = set()
    for pack in document["packs"]:
        if not isinstance(pack, dict):
            raise ValueError("invalid pack")
        pack_id, files = pack.get("packId"), pack.get("files")
        if (not isinstance(pack_id, str) or not pack_id
                or pack_id in seen_packs or not isinstance(files, list)):
            raise ValueError("invalid or duplicate pack")
        seen_packs.add(pack_id)
        for file in files:
            if not isinstance(file, dict):
                raise ValueError("invalid member")
            path, digest, size = file.get("path"), file.get("hash"), file.get("size")
            if (not isinstance(path, str) or not path or len(path) > 4096
                    or any(ord(c) < 32 or ord(c) == 127 for c in path)
                    or chr(92) in path or ":" in path
                    or any(p in ("", ".", "..") for p in path.split("/"))
                    or path in entries):
                raise ValueError("invalid or duplicate member path")
            if (not isinstance(digest, str) or not DIGEST.fullmatch(digest)
                    or type(size) is not int or not 0 <= size <= 2**63 - 1):
                raise ValueError("invalid member digest or size")
            entries[path] = (digest, size)
            if len(entries) > MAX_FILES:
                raise ValueError("too many members")
    return entries


def compare(before, after):
    """Return aggregate file counts and logical bytes; never return paths."""
    old, new = _members(before), _members(after)
    result = {
        "added": {"files": 0, "bytes": 0},
        "removed": {"files": 0, "bytes": 0},
        "modified": {"files": 0, "beforeBytes": 0, "afterBytes": 0},
        "unchanged": {"files": 0, "bytes": 0},
    }
    for path in old.keys() | new.keys():
        if path not in old:
            bucket = result["added"]
            bucket["files"] += 1
            bucket["bytes"] += new[path][1]
        elif path not in new:
            bucket = result["removed"]
            bucket["files"] += 1
            bucket["bytes"] += old[path][1]
        elif old[path] == new[path]:
            bucket = result["unchanged"]
            bucket["files"] += 1
            bucket["bytes"] += old[path][1]
        else:
            if old[path][0] == new[path][0]:
                raise ValueError("inconsistent size for unchanged digest")
            bucket = result["modified"]
            bucket["files"] += 1
            bucket["beforeBytes"] += old[path][1]
            bucket["afterBytes"] += new[path][1]
    return result


def _load(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("manifest too large")
    return json.loads(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", help="authorized v1 JSON manifest")
    parser.add_argument("after", help="authorized v1 JSON manifest from same world")
    args = parser.parse_args(argv)
    try:
        result = compare(_load(args.before), _load(args.after))
    except (OSError, ValueError, RecursionError):
        print("revision diff: invalid or unreadable manifest", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

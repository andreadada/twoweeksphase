"""Incremental offline exchange between two independent revision stores.

The receiver reviews the manifest/policy first and asks only for missing
objects. No network service, remote URL, archive extraction, or implicit
publication. A bundle contains private gameplay data; transfer it securely.
"""
from pathlib import Path
import stat

from . import cache, instance, model, revisions


def manifest_from_file(path, world_id):
    raw = revisions.read_bounded(Path(path), revisions.MAX_MANIFEST)
    revision = revisions.Revision.parse(revisions.decode(raw))
    if (revision.descriptor.world_id != world_id
            or revisions.canonical(revision.as_dict()) != raw):
        raise revisions.RevisionFailure("Manifest is not canonical or belongs to another world.")
    return revision


def offer(store, manifest_id, output):
    revision = store.get(manifest_id)
    store.verify(revision)
    # Exclusive creation; a partial file is rejected by canonical parsing.
    with Path(output).open("xb") as stream:
        stream.write(revisions.canonical(revision.as_dict()))
    return {"manifestId": revision.manifest_id, "objects": len(revision.objects()),
            "policyDigest": revision.policy.digest}


def request(store, revision, approved_policy):
    if revision.policy.digest != instance.digest(approved_policy):
        raise revisions.RevisionFailure("Incoming state policy is not locally approved.")
    plan = store.plan(revision)
    if plan["invalid"]:
        raise revisions.RevisionFailure("Receiver contains invalid objects; explicit repair required.")
    return {"schemaVersion": 1, "worldId": store.world_id,
            "manifestId": revision.manifest_id,
            "missingObjects": [row["sha256"] for row in plan["missing"]]}


def parse_request(value, revision):
    data = instance.exact(value, {"schemaVersion", "worldId", "manifestId", "missingObjects"})
    if (type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1
            or data["worldId"] != revision.descriptor.world_id
            or data["manifestId"] != revision.manifest_id):
        raise model.InvalidData("Exchange request identity mismatch.")
    rows = data["missingObjects"]
    if not isinstance(rows, list) or len(rows) > revisions.MAX_CHUNKS:
        raise model.InvalidData("Exchange request object count exceeds limit.")
    requested = [instance.digest(key) for key in rows]
    if len(set(requested)) != len(requested) or set(requested) - set(revision.objects()):
        raise model.InvalidData("Request names duplicate or unrelated objects.")
    return sorted(requested)


def export_bundle(store, manifest_id, destination, missing=None):
    revision = store.get(manifest_id)
    store.verify(revision)
    objects = revision.objects()
    keys = sorted(objects) if missing is None else parse_request(missing, revision)
    dest = Path(destination)
    if dest.resolve().is_relative_to(store.root.resolve()) or store.root.resolve().is_relative_to(dest.resolve()):
        raise revisions.RevisionFailure("Exchange bundle must be outside the store.")
    dest.mkdir(mode=0o700)
    marker = dest / ".incomplete"
    revisions.atomic_write(marker, b"Exchange export incomplete.\n")
    folder = dest / "objects"
    folder.mkdir(mode=0o700)
    transferred = 0
    for digest in keys:
        data = store.object_bytes(digest, objects[digest])
        revisions.atomic_write(folder / digest, data)
        transferred += len(data)
    revisions.atomic_write(dest / "manifest.json", revisions.canonical(revision.as_dict()))
    revisions.atomic_write(dest / "bundle.json", revisions.canonical({
        "schemaVersion": 1, "manifestId": manifest_id, "objects": keys}))
    marker.unlink()
    revisions.sync_directory(dest)
    return {"manifestId": manifest_id, "exportedObjects": len(keys),
            "exportedObjectBytes": transferred,
            "metadataBytes": (dest / "manifest.json").stat().st_size + (dest / "bundle.json").stat().st_size}


def import_bundle(store, directory, approved_policy):
    root = Path(directory)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise revisions.RevisionFailure("Bundle must be a real directory.")
    if root.resolve().is_relative_to(store.root.resolve()) or store.root.resolve().is_relative_to(root.resolve()):
        raise revisions.RevisionFailure("Exchange bundle must be outside the store.")
    if {p.name for p in root.iterdir()} != {"manifest.json", "bundle.json", "objects"}:
        raise revisions.RevisionFailure("Bundle is incomplete or contains unexpected files.")
    revision = manifest_from_file(root / "manifest.json", store.world_id)
    if revision.policy.digest != instance.digest(approved_policy):
        raise revisions.RevisionFailure("Incoming state policy is not locally approved.")
    raw = revisions.decode(revisions.read_bounded(root / "bundle.json", revisions.MAX_MANIFEST))
    data = instance.exact(raw, {"schemaVersion", "manifestId", "objects"})
    if (type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1
            or data["manifestId"] != revision.manifest_id):
        raise revisions.RevisionFailure("Bundle identity mismatch.")
    objects = revision.objects()
    keys = parse_request({"schemaVersion": 1, "worldId": store.world_id,
                          "manifestId": revision.manifest_id, "missingObjects": data["objects"]}, revision)
    folder = root / "objects"
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise revisions.RevisionFailure("Bundle object folder must be a real directory.")
    if {p.name for p in folder.iterdir()} != set(keys):
        raise revisions.RevisionFailure("Bundle object set does not match its index.")
    with store.lock():
        plan = store.plan(revision)
        if plan["invalid"]:
            raise revisions.RevisionFailure("Receiver contains invalid objects; explicit repair required.")
        required = {row["sha256"] for row in plan["missing"]}
        if required - set(keys):
            raise revisions.RevisionFailure("Bundle is missing required objects; request a fresh exchange.")
        remaining = max(0, store.limit - store.used_bytes())
        transferred = 0
        # Validate even extra objects requested before the receiver acquired
        # them elsewhere. The sender's bytes never overwrite a verified object.
        for digest in keys:
            blob = revisions.read_bounded(folder / digest, objects[digest])
            if len(blob) != objects[digest] or revisions.sha(blob) != digest:
                raise revisions.RevisionFailure("Bundle contains a corrupt object.")
            written = store._put_chunk(digest, blob, remaining)
            remaining -= written
            transferred += written
        store.verify(revision)
        store._save_manifest(revision, remaining)
    return {"manifestId": revision.manifest_id, "importedObjectBytes": transferred,
            "reusedObjectBytes": plan["reusedBytes"], "headChanged": False}

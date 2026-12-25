"""Validated desktop workflow for an existing Paper transfer pilot.

No executable is launched by these operations. The user selects a private
local store and explicitly approves a policy and executable digests.
"""
from pathlib import Path
from . import api, cache, instance, model, revisions


def workspaces(raw):
    rows = []
    for value in model.array(raw):
        row = model.obj(value)
        head = row.get("headManifest")
        rows.append({"worldId": model.identifier(row.get("worldId")),
                     "name": model.text(row.get("name")),
                     "headManifest": None if head is None else instance.digest(head)})
    return model._unique(rows, "worldId")


def history(raw):
    rows = []
    for value in model.array(raw):
        row = model.obj(value)
        parent = row.get("parentManifest")
        rows.append({"manifestId": instance.digest(row.get("manifestId")),
                     "parentManifest": None if parent is None else instance.digest(parent),
                     "revisionId": model.identifier(row.get("revisionId")),
                     "createdAt": model.timestamp(row.get("createdAt")),
                     "fileCount": model.integer(row.get("fileCount"), revisions.MAX_FILES),
                     "logicalBytes": model.integer(row.get("logicalBytes"), revisions.MAX_REVISION)})
    return model._unique(rows, "manifestId")


def recover_status(client, store, candidate):
    """Distinguish a confirmed publication from a retryable or stale candidate."""
    rev = store.get(candidate)
    head = client.head(store.world_id)
    if head == candidate:
        state = "published"
    elif head == rev.parent:
        state = "parent-current"
    else:
        state = "diverged"
    return {"candidate": candidate, "remoteHead": head, "localHead": store.head(),
            "state": state, "automaticPublish": False}


def plan(client, world, manifest_id):
    """Fetch metadata only; require review before downloading private state."""
    world, manifest_id = model.identifier(world), instance.digest(manifest_id)
    row = model.obj(client._request("GET", client.path(world)+"/revisions/"+manifest_id))
    raw = row.get("manifestJson")
    if row.get("manifestId") != manifest_id or not isinstance(raw, str) or len(raw)>2*1024*1024:
        raise api.ApiFailure("Manifest response invalid.")
    rev = revisions.Revision.parse(revisions.decode(raw))
    if (rev.manifest_id != manifest_id or rev.descriptor.world_id != world
            or revisions.canonical(rev.as_dict()).decode("ascii") != raw):
        raise api.ApiFailure("Manifest identity mismatch.")
    return rev


def details(rev):
    desc = rev.descriptor
    return {"worldId": desc.world_id, "revisionId": desc.revision_id,
            "manifestId": rev.manifest_id, "policyDigest": rev.policy.digest,
            "minecraftVersion": desc.runtime.minecraft_version,
            "paperBuild": desc.runtime.build, "javaMajor": desc.runtime.java_major,
            "crossplayDeclared": desc.crossplay.enabled,
            "policy": rev.policy.as_dict(), "files": len(rev.files),
            "logicalBytes": sum(f.size for f in rev.files),
            "artifacts": [{"path": p, "sha256": a.sha256, "size": a.size,
                           "source": a.source, "license": a.license} for p,a in desc.destinations()]}


def pull(client, store_path, rev, approved_policy):
    if rev.policy.digest != instance.digest(approved_policy):
        raise model.InvalidData("Policy digest differs from the reviewed policy.")
    store = revisions.Store(Path(store_path), rev.descriptor.world_id)
    return client.pull(store, rev.manifest_id, approved_policy=approved_policy)


def prepare(store_path, rev, cache_path, approvals_path, target, approved_policy):
    store = revisions.Store(Path(store_path), rev.descriptor.world_id)
    return store.stage(rev.manifest_id, cache.Cache(cache_path), instance.load_approvals(approvals_path),
                       instance.digest(approved_policy), Path(target))

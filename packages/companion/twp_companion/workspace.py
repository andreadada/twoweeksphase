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


def compare(before,after):
    """Metadata diff only; no raw world/player/config contents are returned."""
    if before.descriptor.world_id!=after.descriptor.world_id:
        raise model.InvalidData("Cannot compare revisions across worlds.")
    old={f.path:f for f in before.files}
    new={f.path:f for f in after.files}
    counts={k:{"files":0,"beforeBytes":0,"afterBytes":0} for k in ("added","removed","modified","unchanged")}
    categories={}
    for path in sorted(old.keys()|new.keys()):
        a,b=old.get(path),new.get(path)
        key="added" if a is None else "removed" if b is None else "unchanged" if a==b else "modified"
        root=path.split("/",1)[0]
        category="world" if root in revisions.WORLD_ROOTS else "plugins" if root=="plugins" else "configuration"
        bucket=categories.setdefault(category,{k:0 for k in counts})
        bucket[key]+=1
        counts[key]["files"]+=1
        counts[key]["beforeBytes"]+=a.size if a else 0
        counts[key]["afterBytes"]+=b.size if b else 0
    known=before.objects()
    incoming=after.objects()
    return {"before":before.manifest_id,"after":after.manifest_id,"changes":counts,
            "categories":categories,"reusableObjectBytes":sum(n for d,n in incoming.items() if known.get(d)==n),
            "newObjectBytes":sum(n for d,n in incoming.items() if known.get(d)!=n),
            "policyChanged":before.policy.digest!=after.policy.digest,
            "descriptorChanges":instance.compare_instances(before.descriptor,after.descriptor)}


def import_initial(client,world,store_path,working,descriptor_path,policy_path,approved_policy,*,confirmed=False):
    """Create the initial remote revision from a reviewed stopped instance."""
    if confirmed is not True:
        raise model.InvalidData("Explicit initial state transfer approval required.")
    world=model.identifier(world)
    descriptor=instance.load_instance(descriptor_path)
    if descriptor.world_id!=world or descriptor.parent_id is not None:
        raise model.InvalidData("Initial descriptor must match the empty workspace.")
    policy=revisions.Policy.parse(instance.read_json(policy_path),descriptor)
    if policy.digest!=instance.digest(approved_policy):
        raise model.InvalidData("Reviewed policy digest mismatch.")
    if client.head(world) is not None:
        raise api.ApiFailure("Workspace already has a published revision.")
    store=revisions.Store(Path(store_path),world)
    if store.head() is not None:
        raise revisions.RevisionFailure("Initial import requires an unpublished local store.")
    captured=store.capture(Path(working),descriptor,policy,None,reviewed_offline=True)
    mid=captured["manifestId"]
    result=client.push(store,mid,approved_policy=policy.digest,confirmed=True)
    return dict(result,localHeadChanged=False)


def lan_status(client,world):
    from . import lan
    world=model.identifier(world)
    row=model.obj(client.lan_status(world))
    if row.get("worldId")!=world or row.get("internetGateway") is not False:
        raise model.InvalidData("Invalid private LAN status.")
    epoch=model.integer(row.get("runtimeEpoch"),2**63-1)
    phase=row.get("phase")
    if phase not in {"idle","host-starting","host-live","host-finalizing","handoff-waiting"}:
        raise model.InvalidData("Invalid host phase.")
    presence=row.get("lan")
    result={"worldId":world,"runtimeEpoch":epoch,"phase":phase,"lan":None,"internetGateway":False}
    if presence is None:
        return result
    presence=model.obj(presence)
    if phase!="host-starting" or presence.get("runtimeEpoch")!=epoch:
        raise model.InvalidData("LAN hint is not bound to current host.")
    endpoint=model.obj(presence.get("endpoint"))
    address=lan.private_address(endpoint.get("address"))
    java=model.integer(endpoint.get("javaPort"),65535)
    bedrock=endpoint.get("bedrockPort")
    if bedrock is not None:
        bedrock=model.integer(bedrock,65535)
    if java<1024 or bedrock is not None and (bedrock<1024 or bedrock==java):
        raise model.InvalidData("Invalid LAN port.")
    result["lan"]={"endpoint":{"address":address,"javaPort":java,"bedrockPort":bedrock},
                   "runtimeEpoch":epoch,"expiresMs":model.integer(presence.get("expiresMs"),2**63-1)}
    return result

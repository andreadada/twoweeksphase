"""Explicit, authenticated transfer pilot; never a game connection."""
import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request

from . import api, instance, model, revisions

MAX_MANIFEST = 2 * 1024 * 1024
MAX_LOGICAL = 128 * 1024 * 1024


class PaperClient(api.Client):
    def _request(self, method, path, *, value=None, blob=None, authority=None, binary=False):
        headers = {"Authorization": "Bearer " + self._token,
                   "Accept": "application/octet-stream" if binary else "application/json",
                   "Cache-Control": "no-store", "X-SharedWorld-Version": "0.5.7"}
        data = None
        if value is not None:
            data = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")
            headers["Content-Type"] = "application/json"
        if blob is not None:
            data = blob
            headers["Content-Type"] = "application/octet-stream"
        if authority is not None:
            headers["X-SharedWorld-Runtime-Epoch"] = str(authority["runtimeEpoch"])
            headers["X-SharedWorld-Host-Token"] = authority["hostToken"]
        request = Request(self.base + path, method=method, headers=headers, data=data)
        limit = revisions.CHUNK_BYTES if binary else api.MAX_BODY
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                if response.status not in (200, 201):
                    raise api.ApiFailure("Unexpected Paper response.", response.status)
                expected = "application/octet-stream" if binary else "application/json"
                if response.headers.get_content_type() != expected:
                    raise api.ApiFailure("Unexpected Paper response type.")
                raw = response.read(limit + 1)
        except HTTPError as error:
            status = error.code
            error.close()
            raise api.ApiFailure("Paper request rejected; check membership, lease, head and pilot limits.", status) from None
        except (URLError, TimeoutError, OSError, HTTPException):
            raise api.ApiFailure("Paper request interrupted; check published head before retrying.") from None
        if len(raw) > limit:
            raise api.ApiFailure("Paper response exceeds local limit.")
        return raw if binary else revisions.decode(raw)

    def paper_worlds(self):
        return self._request("GET", "/paper/worlds")

    def create(self, name):
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c)<32 for c in name):
            raise model.InvalidData("Invalid workspace name.")
        return self._request("POST", "/paper/worlds", value={"name": name})

    @staticmethod
    def path(world):
        return "/paper/worlds/" + model.identifier(world)

    def head(self, world):
        result = self._request("GET", self.path(world) + "/head")
        if result.get("worldId") != world:
            raise api.ApiFailure("Workspace response identity mismatch.")
        value = result.get("headManifest")
        return None if value is None else instance.digest(value)

    def history(self, world):
        return self._request("GET", self.path(world) + "/revisions")

    def lan_status(self, world):
        return self._request("GET",self.path(world)+"/lan")

    def usage(self, world):
        return self._request("GET",self.path(world)+"/usage")

    def discard_unreferenced(self, world, expected_head, *, confirmed=False):
        if confirmed is not True:
            raise model.InvalidData("Explicit abandonment of unpublished remote chunks is required.")
        if expected_head is not None:
            expected_head=instance.digest(expected_head)
        if self.head(world)!=expected_head:
            raise api.ApiFailure("Remote head changed; review usage again.")
        authority=self.acquire(world)
        path=self.path(world)
        try:
            return self._request("POST",path+"/discard-unreferenced",
                value=dict(authority,expectedHead=expected_head,confirmDiscard=True))
        finally:
            try:
                self._request("POST",path+"/release",value=authority)
            except api.ApiFailure:
                pass

    def acquire(self, world):
        value = self._request("POST", self.path(world) + "/lease", value={})
        if value.get("action") != "host":
            waiter = value.get("waiterSessionId")
            if isinstance(waiter, str):
                try:
                    self._request("POST", self.path(world) + "/cancel", value={"waiterSessionId": waiter})
                except api.ApiFailure:
                    pass
            raise api.ApiFailure("Transfer lease unavailable; no data was published.")
        assignment = value.get("assignment")
        if not isinstance(assignment, dict):
            raise api.ApiFailure("Transfer authority missing.")
        epoch = model.integer(assignment.get("runtimeEpoch"), 2**63-1)
        token = assignment.get("hostToken")
        if not isinstance(token, str) or not 1 <= len(token) <= 256 or any(not 33 <= ord(c) <= 126 for c in token):
            raise api.ApiFailure("Transfer authority invalid.")
        return {"runtimeEpoch": epoch, "hostToken": token}

    def push(self, store, manifest_id, *, approved_policy, confirmed=False, authority=None):
        if confirmed is not True:
            raise model.InvalidData("Explicit review and transfer consent required.")
        rev = store.get(manifest_id)
        if rev.policy.digest != instance.digest(approved_policy):
            raise model.InvalidData("State policy not locally approved.")
        store.verify(rev)
        raw = revisions.canonical(rev.as_dict())
        if len(raw) > MAX_MANIFEST or sum(f.size for f in rev.files) > MAX_LOGICAL:
            raise model.InvalidData("Revision exceeds remote pilot limits.")
        world = store.world_id
        head = self.head(world)
        if head == manifest_id:
            return {"manifestId": manifest_id, "uploadedBytes": 0, "alreadyPublished": True}
        if head != rev.parent:
            raise api.ApiFailure("Remote head differs from candidate parent.")
        own_authority = authority is None
        if own_authority:
            authority = self.acquire(world)
        path = self.path(world)
        body = dict(authority, manifestJson=raw.decode("ascii"))
        uploaded = 0
        release_ok = False
        try:
            plan = self._request("POST", path + "/plan", value=body)
            if plan.get("manifestId") != manifest_id or plan.get("headManifest") != head:
                raise api.ApiFailure("Transfer plan identity mismatch.")
            objects = rev.objects()
            missing = {}
            for row in model.array(plan.get("missing")):
                key = instance.digest(row.get("sha256"))
                size = model.integer(row.get("size"), revisions.CHUNK_BYTES)
                if key in missing or objects.get(key) != size:
                    raise api.ApiFailure("Transfer plan requests an unexpected object.")
                missing[key] = size
            for key, size in missing.items():
                self._request("POST", path + "/progress", value=authority)
                result = self._request("PUT", path + "/objects/" + key,
                                       blob=store.object_bytes(key, size), authority=authority)
                if result.get("sha256") != key:
                    raise api.ApiFailure("Upload acknowledgement mismatch.")
                uploaded += size
            self._request("POST", path + "/progress", value=authority)
            result = self._request("POST", path + "/publish", value=body)
            if result.get("manifestId") != manifest_id:
                raise api.ApiFailure("Publication acknowledgement mismatch; check head.")
        finally:
            if own_authority:
                try:
                    self._request("POST", path + "/release", value=authority)
                    release_ok = True
                except api.ApiFailure:
                    pass
        return {"manifestId": manifest_id, "uploadedBytes": uploaded,
                "alreadyPublished": False, "leaseReleaseConfirmed": release_ok}

    def pull(self, store, manifest_id, *, approved_policy):
        world = store.world_id
        manifest_id = self.head(world) if manifest_id is None else instance.digest(manifest_id)
        if manifest_id is None:
            raise api.ApiFailure("Workspace has no published revision.")
        path = self.path(world) + "/revisions/" + manifest_id
        result = self._request("GET", path)
        raw = result.get("manifestJson")
        if not isinstance(raw, str) or len(raw)>MAX_MANIFEST or result.get("manifestId") != manifest_id:
            raise api.ApiFailure("Manifest response invalid.")
        rev = revisions.Revision.parse(revisions.decode(raw))
        if (rev.manifest_id != manifest_id or rev.descriptor.world_id != world
                or revisions.canonical(rev.as_dict()).decode("ascii") != raw):
            raise api.ApiFailure("Remote manifest identity mismatch.")
        if rev.policy.digest != instance.digest(approved_policy):
            raise model.InvalidData("Incoming state policy is not locally approved.")
        with store.lock():
            remaining = max(0, store.limit - store.used_bytes())
            plan = store.plan(rev)
            if plan["invalid"]:
                raise revisions.RevisionFailure("Local objects are corrupt; repair explicitly.")
            downloaded = 0
            for row in plan["missing"]:
                key, size = row["sha256"], row["size"]
                data = self._request("GET", path + "/objects/" + key, binary=True)
                if len(data) != size:
                    raise api.ApiFailure("Downloaded object length mismatch.")
                written = store._put_chunk(key, data, remaining)
                downloaded += written
                remaining -= written
            store.verify(rev)
            store._save_manifest(rev, remaining)
        return {"manifestId": manifest_id, "downloadedBytes": downloaded,
                "reusedBytes": plan["reusedBytes"], "headChanged": False}

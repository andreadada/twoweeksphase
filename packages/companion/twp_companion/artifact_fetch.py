"""Explicit local approval of remote artifact distribution.

No backend bearer, redirect, automatic URL selection or execution. A remote
descriptor is not permission to fetch. The operator supplies a separate
catalog of reviewed, exact source URLs and approvals for their digests.
"""
import hashlib
import os
from pathlib import Path
import ssl
import tempfile
from urllib.request import build_opener, HTTPSHandler, ProxyHandler, Request
from urllib.error import URLError, HTTPError
from http.client import HTTPException

from . import api, cache, instance, model


def catalog(raw, descriptor):
    value = instance.exact(raw, {"schemaVersion", "sources"})
    if type(value["schemaVersion"]) is not int or value["schemaVersion"] != 1:
        raise model.InvalidData("Unsupported artifact catalog version.")
    known = descriptor.artifacts()
    result = {}
    for raw_row in model.array(value["sources"]):
        row = instance.exact(raw_row, {"sha256", "url"})
        digest = instance.digest(row["sha256"])
        url = instance.source_url(row["url"])
        if digest in result or digest not in known or url != known[digest].source:
            raise model.InvalidData("Artifact source is duplicated or not pinned by the descriptor.")
        result[digest] = url
    return result


def fetch(descriptor, local_cache, approvals, sources, *, confirmed=False, opener=None):
    if confirmed is not True:
        raise model.InvalidData("Explicit approval of remote downloads is required.")
    artifacts = descriptor.artifacts()
    if set(artifacts) - approvals:
        raise model.InvalidData("Approve every executable digest before download.")
    urls = catalog(sources, descriptor)
    missing = {key: a for key, a in artifacts.items() if local_cache.status(a) != "verified"}
    if set(missing) - set(urls):
        raise model.InvalidData("Every missing artifact requires a reviewed exact source URL.")
    opener = opener or build_opener(ProxyHandler({}), api.NoRedirect(),
                                    HTTPSHandler(context=ssl.create_default_context()))
    transferred = 0
    for key, a in sorted(missing.items()):
        # Use the cache's writer lock and quota throughout the download.
        with local_cache._lock():
            if local_cache.status(a) == "verified":
                continue
            if local_cache.used_bytes() + a.size > local_cache.limit:
                raise cache.CacheFailure("Insufficient artifact cache quota.")
            fd, name = tempfile.mkstemp(prefix=".incoming-", dir=local_cache.root)
            temp = Path(name)
            try:
                request = Request(urls[key], method="GET", headers={
                    "Accept": "application/octet-stream, application/java-archive",
                    "Accept-Encoding": "identity", "User-Agent": "TwoWeeksPhase-Companion-Preview"})
                count = 0
                digest = hashlib.sha256()
                with os.fdopen(fd, "wb") as stream:
                    try:
                        with opener.open(request, timeout=20) as response:
                            if response.status != 200 or response.geturl() != urls[key]:
                                raise cache.CacheFailure("Artifact source changed or returned an error.")
                            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                                raise cache.CacheFailure("Unexpected encoded artifact response.")
                            length = response.headers.get("Content-Length")
                            if length is not None and length != str(a.size):
                                raise cache.CacheFailure("Artifact response size differs from the pin.")
                            while True:
                                block = response.read(min(cache.CHUNK, a.size - count + 1))
                                if not block:
                                    break
                                count += len(block)
                                if count > a.size:
                                    raise cache.CacheFailure("Artifact exceeds declared size.")
                                digest.update(block)
                                stream.write(block)
                    except (URLError, HTTPError, TimeoutError, HTTPException, OSError):
                        raise cache.CacheFailure("Approved artifact download failed; no executable was published.") from None
                    if count != a.size or digest.hexdigest() != key:
                        raise cache.CacheFailure("Remote artifact digest or length mismatch.")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, local_cache._path(key))
                transferred += count
            finally:
                temp.unlink(missing_ok=True)
    return {"schemaVersion": 1, "downloadedBytes": transferred,
            "verifiedArtifacts": len(artifacts), "executed": False,
            "cachePlan": local_cache.plan(descriptor, approvals)}

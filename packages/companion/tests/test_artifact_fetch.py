import io
from email.message import Message
from pathlib import Path
import tempfile
import unittest

from twp_companion import artifact_fetch, cache, model
from test_revisions import descriptor, working


class Response(io.BytesIO):
    status = 200
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url
        self.headers = Message()
        self.headers["Content-Length"] = str(len(data))
    def geturl(self):
        return self.url


class Opener:
    def __init__(self, sources):
        self.sources = sources
        self.requests = []
        self.changed = False
    def open(self, request, timeout):
        self.requests.append(request)
        data = self.sources[request.full_url]
        return Response(data, request.full_url + ("/other" if self.changed else ""))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.desc = descriptor()
        work = working(root / "work")
        self.cache = cache.Cache(root / "cache")
        self.approved = set(self.desc.artifacts())
        self.sources = {"schemaVersion": 1, "sources": [
            {"sha256": key, "url": a.source} for key,a in self.desc.artifacts().items()]}
        self.opener = Opener({a.source: (work / path).read_bytes() for path,a in self.desc.destinations()})

    def test_pinned_download_and_reuse(self):
        result = artifact_fetch.fetch(self.desc, self.cache, self.approved, self.sources,
                                      confirmed=True, opener=self.opener)
        self.assertTrue(result["cachePlan"]["canStage"])
        self.assertFalse(result["executed"])
        self.assertEqual(len(self.opener.requests), len(self.approved))
        self.assertTrue(all(not r.has_header("Authorization") for r in self.opener.requests))
        self.assertEqual(artifact_fetch.fetch(self.desc,self.cache,self.approved,self.sources,
                         confirmed=True,opener=self.opener)["downloadedBytes"],0)

    def test_approval_and_corruption(self):
        with self.assertRaises(model.InvalidData):
            artifact_fetch.fetch(self.desc,self.cache,set(),self.sources,confirmed=True,opener=self.opener)
        self.assertEqual(self.opener.requests,[])
        key = next(iter(self.opener.sources))
        self.opener.sources[key] = b"x"*len(self.opener.sources[key])
        with self.assertRaises(cache.CacheFailure):
            artifact_fetch.fetch(self.desc,self.cache,self.approved,self.sources,confirmed=True,opener=self.opener)
        self.assertEqual(self.cache.status(next(a for a in self.desc.artifacts().values() if a.source==key)),"missing")

    def test_redirect_refused(self):
        self.opener.changed = True
        with self.assertRaises(cache.CacheFailure):
            artifact_fetch.fetch(self.desc,self.cache,self.approved,self.sources,confirmed=True,opener=self.opener)
        self.assertEqual(self.cache.used_bytes(),0)


if __name__ == "__main__":
    unittest.main()

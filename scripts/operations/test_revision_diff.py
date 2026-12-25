import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import revision_diff as diff


def entry(path, digest="a", size=10):
    return {"path": path, "hash": digest * 64, "size": size,
            "contentType": "application/octet-stream"}


def manifest(*files, pack="non-region"):
    return {"formatVersion": 1, "packs": [{"packId": pack, "files": list(files)}]}


class RevisionDiffTests(unittest.TestCase):
    def test_counts_and_bytes(self):
        before = manifest(entry("keep"), entry("remove", size=7), entry("change"))
        after = manifest(entry("keep"), entry("add", size=4), entry("change", "b", 20))
        self.assertEqual(diff.compare(before, after), {
            "added": {"files": 1, "bytes": 4},
            "removed": {"files": 1, "bytes": 7},
            "modified": {"files": 1, "beforeBytes": 10, "afterBytes": 20},
            "unchanged": {"files": 1, "bytes": 10},
        })

    def test_pack_rearrangement_is_not_file_change(self):
        result = diff.compare(manifest(entry("world/a")), manifest(entry("world/a"), pack="region"))
        self.assertEqual(result["unchanged"]["files"], 1)
        self.assertEqual(result["modified"]["files"], 0)

    def test_empty(self):
        self.assertEqual(diff.compare(manifest(), manifest())["added"]["bytes"], 0)

    def test_bad_inputs(self):
        invalid = [
            {"formatVersion": 2, "packs": []},
            {"formatVersion": True, "packs": []},
            manifest(entry("../escape")),
            manifest(entry("/absolute")),
            manifest(entry("a"), entry("a")),
            manifest(entry("bad", "x")),
            manifest(entry("bad", size=-1)),
            manifest(entry("bad", size=True)),
            {"formatVersion": 1, "packs": [
                {"packId": "a", "files": [entry("x")]},
                {"packId": "b", "files": [entry("x")]},
            ]},
        ]
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                diff.compare(manifest(), item)

    def test_digest_size_inconsistency(self):
        with self.assertRaises(ValueError):
            diff.compare(manifest(entry("x")), manifest(entry("x", size=11)))

    def test_cli_no_paths_and_failure(self):
        with tempfile.TemporaryDirectory() as root:
            a, b = Path(root) / "a.json", Path(root) / "b.json"
            a.write_text(json.dumps(manifest()), encoding="utf-8")
            b.write_text(json.dumps(manifest(entry("private/path"))), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(diff.main([str(a), str(b)]), 0)
            self.assertNotIn("private/path", out.getvalue())
            self.assertEqual(json.loads(out.getvalue())["added"]["files"], 1)
            b.write_text("invalid", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(diff.main([str(a), str(b)]), 2)
            self.assertNotIn(root, err.getvalue())


if __name__ == "__main__":
    unittest.main()

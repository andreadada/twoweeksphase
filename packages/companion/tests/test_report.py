import base64
import contextlib
import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest

from twp_companion import demo, report
from twp_companion.__main__ import main


class ReportTests(unittest.TestCase):
    def test_synthetic_report_is_labeled_and_script_is_pinned(self):
        world, revisions, compare = demo.sample()
        output = report.render(world, revisions, compare, demo=True, generated_at="test-time")
        self.assertIn("DEMO", output)
        self.assertIn("Revision changes", output)
        self.assertIn("test-time", output)
        self.assertIn("Compared", output)
        digest = base64.b64encode(hashlib.sha256(report.SCRIPT.encode()).digest()).decode()
        self.assertIn("sha256-" + digest, output)
        self.assertNotIn("https://", output)

    def test_html_escapes_all_remote_text(self):
        world, revisions, compare = demo.sample()
        world["name"] = '<img src=x onerror="alert(1)">'
        revisions[0]["minecraftVersion"] = "</td><script>alert(1)</script>"
        output = report.render(world, revisions, compare)
        self.assertIn("&lt;img", output)
        self.assertNotIn("<img src=", output)
        self.assertIn("&lt;/td&gt;&lt;script&gt;", output)
        self.assertEqual(output.count("<script>"), 1)
        self.assertIn("Private offline report", output)

    def test_missing_comparison_is_not_fake_zero(self):
        world, _, _ = demo.sample()
        output = report.render(world, [], None)
        self.assertIn("No pair of retained revisions", output)
        self.assertIn("No retained revisions", output)
        self.assertNotIn("Changes by category", output)

    def test_exclusive_output_and_demo_cli(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "dashboard.html"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["demo", "--output", str(path)]), 0)
            first = path.read_bytes()
            self.assertIn(b"DEMO", first)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["demo", "--output", str(path)]), 2)
            self.assertEqual(path.read_bytes(), first)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()

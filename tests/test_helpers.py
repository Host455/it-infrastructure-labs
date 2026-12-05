import contextlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.file_integrity import baseline, verify
from scripts.journal_verify_report import main as journal_main, summarize


ROOT = Path(__file__).resolve().parents[1]


class JournalReportTests(unittest.TestCase):
    def test_reduced_fixture_has_expected_counts(self):
        with (ROOT / "fixtures/journal_verify_sample.txt").open() as handle:
            result = summarize(handle)
        self.assertEqual(result.as_dict(), {
            "passed": 3, "failed": 2, "ignored_truncated": 1, "status": "needs_attention"
        })
        self.assertEqual(result.exit_code, 1)

    def test_clean_input(self):
        report = summarize(["PASS: /lab/sample.journal\n"])
        self.assertEqual(report.status, "no_issues_reported")
        self.assertEqual(report.exit_code, 0)

    def test_truncated_only_needs_attention(self):
        self.assertEqual(summarize(["Journal file /lab/a is truncated, ignoring file."]).exit_code, 1)

    def test_unrecognized_text_is_inconclusive(self):
        self.assertEqual(summarize(["nothing verified", "PASS:", "FAIL:"]).exit_code, 2)

    def test_unreadable_input(self):
        with TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(journal_main([str(Path(directory) / "absent.txt")]), 2)

    def test_json_output_excludes_path(self):
        target = ROOT / "fixtures/journal_verify_sample.txt"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(journal_main([str(target), "--json"]), 1)
        self.assertNotIn("/lab/", out.getvalue())


class FileIntegrityTests(unittest.TestCase):
    def test_unchanged_and_changed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            item = root / "demo.txt"
            item.write_text("first", encoding="utf-8")
            manifest = baseline(root, ["demo.txt"])
            self.assertEqual(verify(root, manifest), {"demo.txt": "ok"})
            item.write_text("changed", encoding="utf-8")
            self.assertEqual(verify(root, manifest), {"demo.txt": "changed"})

    def test_missing_file(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            item = root / "demo.txt"
            item.write_text("test", encoding="utf-8")
            manifest = baseline(root, ["demo.txt"])
            item.unlink()
            self.assertEqual(verify(root, manifest), {"demo.txt": "missing"})

    def test_reject_path_traversal(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                baseline(Path(directory), ["../outside.txt"])

    def test_reject_absolute_path(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            item = root / "demo.txt"
            item.write_text("test", encoding="utf-8")
            with self.assertRaises(ValueError):
                baseline(root, [str(item.resolve())])

    def test_reject_symlink_escape(self):
        with TemporaryDirectory() as directory:
            parent = Path(directory)
            root = parent / "lab"
            root.mkdir()
            outside = parent / "outside.txt"
            outside.write_text("not a lab file", encoding="utf-8")
            try:
                (root / "link.txt").symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks unavailable on this platform")
            with self.assertRaises(ValueError):
                baseline(root, ["link.txt"])

    def test_reject_invalid_manifest_hash(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                verify(Path(directory), {"version": 1, "algorithm": "sha256", "files": {"a": "bad"}})

    def test_reject_duplicate_file(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a").write_text("data", encoding="utf-8")
            with self.assertRaises(ValueError):
                baseline(root, ["a", "./a"])


if __name__ == "__main__":
    unittest.main()

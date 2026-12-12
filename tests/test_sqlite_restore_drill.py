"""Exercise real SQLite snapshots and the CLI with temporary synthetic data."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.sqlite_restore_drill import (
    Plan,
    Scenario,
    check_restored_database,
    copy_with_backup_api,
    read_plan,
    run_plan,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "sqlite_restore_scenarios.json"
REPORT = ROOT / "fixtures" / "sqlite_restore_report.json"
SCRIPT = ROOT / "scripts" / "sqlite_restore_drill.py"


class RestoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = run_plan(read_plan(FIXTURE))

    def test_online_backup_keeps_committed_wal_records(self):
        online = self.sample["scenarios"][0]
        self.assertTrue(online["source_wal_contains_frames"])
        self.assertEqual(online["status"], "verified")
        self.assertEqual(online["integrity_check"], "ok")
        self.assertEqual(online["restored_count"], 3)
        self.assertEqual(online["restored_through"], 3)

    def test_main_file_copy_passes_integrity_but_misses_required_records(self):
        main_only = self.sample["scenarios"][1]
        self.assertEqual(main_only["source_through_at_snapshot"], 3)
        self.assertEqual(main_only["integrity_check"], "ok")
        self.assertEqual(main_only["restored_through"], 1)
        self.assertEqual(main_only["status"], "behind_required_checkpoint")

    def test_truncated_copy_fails_restore(self):
        truncated = self.sample["scenarios"][2]
        self.assertEqual(truncated["status"], "restore_failed")
        self.assertEqual(truncated["integrity_check"], "not_run")
        self.assertIsNone(truncated["restored_through"])
        self.assertIsNone(truncated["restored_count"])

    def test_restore_preserves_newer_records_on_the_source(self):
        for result in self.sample["scenarios"]:
            self.assertEqual(result["source_through_at_snapshot"], 3)
            self.assertEqual(result["source_through_after_restore"], 4)

    def test_online_snapshot_can_be_healthy_and_too_old(self):
        result = run_plan(Plan(3, 4, (Scenario("early", "online", 2),)))["scenarios"][0]
        self.assertEqual(result["restored_through"], 2)
        self.assertEqual(result["integrity_check"], "ok")
        self.assertEqual(result["status"], "behind_required_checkpoint")

    def test_verified_snapshot_can_recover_beyond_the_required_marker(self):
        result = run_plan(Plan(2, 4, (Scenario("later", "online", 3),)))["scenarios"][0]
        self.assertEqual(result["restored_through"], 3)
        self.assertEqual(result["status"], "verified")

    def test_missing_transaction_fails_even_when_latest_marker_matches(self):
        with TemporaryDirectory() as directory:
            restored = Path(directory) / "gap.db"
            with closing(sqlite3.connect(restored)) as db:
                db.execute("CREATE TABLE store_transactions (transaction_id INTEGER PRIMARY KEY)")
                db.executemany("INSERT INTO store_transactions VALUES (?)", [(1,), (3,)])
                db.commit()
            result = check_restored_database(restored, 3)
            self.assertEqual(result["integrity_check"], "ok")
            self.assertEqual(result["restored_through"], 3)
            self.assertEqual(result["status"], "records_inconsistent")

    def test_backup_refuses_to_overwrite_existing_destination(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "existing.db"
            original = b"disposable validation marker"
            path.write_bytes(original)
            with self.assertRaises(FileExistsError):
                copy_with_backup_api(path, path)
            self.assertEqual(path.read_bytes(), original)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "plan.json"
        self.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def read_fixture(self):
        self.path.write_text(json.dumps(self.fixture), encoding="utf-8")
        return read_plan(self.path)

    def test_plan_accepts_synthetic_cases_in_order(self):
        plan = self.read_fixture()
        self.assertEqual(plan.required_through, 3)
        self.assertEqual([case.method for case in plan.scenarios], [
            "online", "main-file-only", "truncated-online"
        ])

    def test_required_checkpoint_cannot_exceed_final_checkpoint(self):
        self.fixture["required_through"] = 5
        with self.assertRaisesRegex(ValueError, "required_through"):
            self.read_fixture()

    def test_snapshot_cannot_exceed_final_checkpoint(self):
        self.fixture["scenarios"][0]["snapshot_through"] = 5
        with self.assertRaisesRegex(ValueError, "snapshot_through"):
            self.read_fixture()

    def test_boolean_is_rejected_as_a_numeric_checkpoint(self):
        self.fixture["source_final_through"] = True
        with self.assertRaisesRegex(ValueError, "source_final_through"):
            self.read_fixture()

    def test_unknown_method_is_rejected(self):
        self.fixture["scenarios"][0]["method"] = "unsupported"
        with self.assertRaisesRegex(ValueError, "method must be"):
            self.read_fixture()

    def test_duplicate_label_is_rejected(self):
        self.fixture["scenarios"].append(self.fixture["scenarios"][0])
        with self.assertRaisesRegex(ValueError, "duplicate label"):
            self.read_fixture()

    def test_empty_or_oversized_case_list_is_rejected(self):
        scenario = self.fixture["scenarios"][0]
        for entries in ([], [scenario] * 13):
            with self.subTest(size=len(entries)):
                self.fixture["scenarios"] = entries
                with self.assertRaisesRegex(ValueError, "between 1 and 12"):
                    self.read_fixture()


class CLITests(unittest.TestCase):
    def run_cli(self, path):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def test_mixed_sample_has_exit_one_and_matches_committed_report(self):
        result = self.run_cli(FIXTURE)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, REPORT.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(result.stdout)["counts"], {"verified": 1, "needs_review": 2})

    def test_verified_only_plan_exits_zero(self):
        document = json.loads(FIXTURE.read_text(encoding="utf-8"))
        document["scenarios"] = document["scenarios"][:1]
        with TemporaryDirectory() as directory:
            plan = Path(directory) / "verified.json"
            plan.write_text(json.dumps(document), encoding="utf-8")
            result = self.run_cli(plan)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["counts"], {"verified": 1, "needs_review": 0})

    def test_malformed_plan_exits_two(self):
        with TemporaryDirectory() as directory:
            plan = Path(directory) / "invalid.json"
            plan.write_text("{", encoding="utf-8")
            result = self.run_cli(plan)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("error:", result.stderr)


if __name__ == "__main__":
    unittest.main()

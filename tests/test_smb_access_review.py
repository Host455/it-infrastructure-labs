"""Test the allow-only model, input checks, and reproducible CLI output."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts.smb_access_review import evaluate_request, read_plan, review


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "smb_access_synthetic.json"
REPORT = ROOT / "fixtures" / "smb_access_report.json"
SCRIPT = ROOT / "scripts" / "smb_access_review.py"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.plan = read_plan(FIXTURE)
        self.rows = {row["id"]: row for row in review(self.plan)["requests"]}

    def test_smb_uses_grants_from_both_layers(self):
        row = self.rows["r-floor-read"]
        self.assertEqual(row["decision"], "allow")
        self.assertEqual(row["share_granted_by"], ["g-share-read"])
        self.assertEqual(row["ntfs_granted_by"], ["g-files-edit"])

    def test_share_only_block(self):
        row = self.rows["r-floor-smb-write"]
        self.assertEqual(row["blocked_by"], ["share"])
        self.assertEqual(row["finding"], "unexpected_deny")

    def test_ntfs_only_block(self):
        row = self.rows["r-ops-smb-write"]
        self.assertEqual(row["blocked_by"], ["ntfs"])
        self.assertEqual(row["finding"], "unexpected_deny")

    def test_both_layers_block(self):
        self.assertEqual(self.rows["r-visitor-write"]["blocked_by"], ["share", "ntfs"])

    def test_local_write_skips_share_gate(self):
        row = self.rows["r-floor-local-write"]
        self.assertIsNone(row["share_granted_by"])
        self.assertEqual(row["decision"], "allow")

    def test_wider_group_membership_creates_unexpected_allow(self):
        row = self.rows["r-contractor-read"]
        self.assertEqual(row["finding"], "unexpected_allow")
        self.assertEqual(row["decision"], "allow")

    def test_direct_and_group_grants_can_combine(self):
        self.plan["share_allows"]["u-floor"] = ["write"]
        row = evaluate_request(self.plan, self.plan["requests"][1])
        self.assertEqual(row["decision"], "allow")
        self.assertEqual(row["share_granted_by"], ["u-floor"])
        self.assertEqual(row["ntfs_granted_by"], ["g-files-edit"])

    def test_multiple_grants_have_stable_sorted_evidence(self):
        self.plan["share_allows"]["u-floor"] = ["read"]
        row = evaluate_request(self.plan, self.plan["requests"][0])
        self.assertEqual(row["share_granted_by"], ["g-share-read", "u-floor"])

    def test_comparison_is_a_read_only_operation(self):
        original = deepcopy(self.plan)
        review(self.plan)
        self.assertEqual(original, self.plan)

    def test_three_narrow_membership_corrections_match_intent(self):
        self.plan["users"]["u-floor"] = ["g-share-edit", "g-files-edit"]
        self.plan["users"]["u-ops"] = ["g-share-edit", "g-files-edit"]
        self.plan["users"]["u-contractor"] = ["g-files-read"]
        self.assertEqual(review(self.plan)["counts"], {
            "expected": 6, "unexpected_allow": 0, "unexpected_deny": 0,
        })


class PlanTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.input = Path(directory.name) / "public-lab.json"
        self.plan = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def assert_invalid(self, pattern):
        self.input.write_text(json.dumps(self.plan), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, pattern):
            read_plan(self.input)

    def test_undeclared_group_rejected(self):
        self.plan["users"]["u-floor"].append("g-missing")
        self.assert_invalid("unknown")

    def test_undeclared_principal_rejected(self):
        self.plan["ntfs_allows"]["u-unknown"] = ["read"]
        self.assert_invalid("undeclared principal")

    def test_unsupported_action_rejected(self):
        self.plan["share_allows"]["g-share-read"] = ["delete"]
        self.assert_invalid("unknown")

    def test_non_string_request_value_rejected(self):
        self.plan["requests"][0]["action"] = ["write"]
        self.assert_invalid("invalid action")

    def test_duplicate_request_rejected(self):
        self.plan["requests"].append(deepcopy(self.plan["requests"][0]))
        self.assert_invalid("unique r- aliases")

    def test_duplicate_json_keys_rejected(self):
        self.input.write_text('{"groups": [], "groups": []}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            read_plan(self.input)

    def test_explicit_deny_field_is_out_of_scope(self):
        self.plan["ntfs_denies"] = {"g-files-edit": ["write"]}
        self.assert_invalid("exactly these fields")


class CLITests(unittest.TestCase):
    def run_cli(self, path):
        return subprocess.run([sys.executable, str(SCRIPT), str(path)],
                              capture_output=True, text=True, timeout=10, check=False)

    def test_fixture_exits_one_and_reproduces_report(self):
        result = self.run_cli(FIXTURE)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, REPORT.read_text(encoding="utf-8"))

    def test_conforming_fixture_exits_zero(self):
        plan = read_plan(FIXTURE)
        plan["requests"] = [plan["requests"][0]]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "one-case.json"
            path.write_text(json.dumps(plan), encoding="utf-8")
            result = self.run_cli(path)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_fixture_exits_two(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text("{", encoding="utf-8")
            result = self.run_cli(path)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()

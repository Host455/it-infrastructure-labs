from __future__ import annotations

import csv
from dataclasses import replace
from datetime import timedelta
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.ad_account_audit import Account, FIELDS, audit_accounts, parse_timestamp, read_accounts

ROOT = Path(__file__).resolve().parents[1]
NOW = parse_timestamp("2026-12-06T00:00:00Z")
BASE = Account.from_row({
    "account_id": "lab-normal", "account_kind": "human", "enabled": "true",
    "created_utc": "2026-01-01T00:00:00Z", "last_logon_utc": "2026-12-01T00:00:00Z",
    "password_never_expires": "false", "expires_utc": "",
})


def rules(account):
    return [f["rule"] for f in audit_accounts([account], NOW)["findings"]]


def csv_text(*rows):
    handle = io.StringIO(newline="")
    writer = csv.writer(handle)
    writer.writerow(FIELDS)
    writer.writerows(rows)
    return handle.getvalue()


VALID_ROW = ["lab-001", "human", "true", "2026-01-01T00:00:00Z",
             "2026-12-01T00:00:00Z", "false", ""]


class AccountReviewTests(unittest.TestCase):
    def test_fixture_summary_and_rules(self):
        with (ROOT / "fixtures/ad_accounts_synthetic.csv").open(newline="") as handle:
            accounts = read_accounts(handle)
        result = audit_accounts(accounts, NOW)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["summary"], {
            "accounts": 10, "enabled": 9, "disabled": 1, "accounts_with_findings": 7,
            "findings": 8, "findings_by_rule": {
                "enabled_but_expired": 1, "expiry_due_soon": 2, "future_logon_timestamp": 1,
                "missing_logon_evidence": 1, "password_expiry_exception": 1, "stale_activity_review": 2,
            }})
        self.assertEqual(audit_accounts(reversed(accounts), NOW), result)

    def test_normal_and_empty_not_equivalent(self):
        self.assertEqual(audit_accounts([BASE], NOW)["status"], "no_findings")
        self.assertEqual(audit_accounts([], NOW)["status"], "no_data")

    def test_stale_boundary_inclusive(self):
        edge = replace(BASE, last_logon_utc=NOW - timedelta(days=90))
        self.assertEqual(rules(edge), ["stale_activity_review"])
        self.assertEqual(rules(replace(edge, last_logon_utc=edge.last_logon_utc + timedelta(seconds=1))), [])

    def test_expiry_boundary_and_already_expired(self):
        self.assertEqual(rules(replace(BASE, expires_utc=NOW)), ["enabled_but_expired"])
        self.assertEqual(rules(replace(BASE, expires_utc=NOW + timedelta(days=14))), ["expiry_due_soon"])
        self.assertEqual(rules(replace(BASE, expires_utc=NOW + timedelta(days=14, seconds=1))), [])

    def test_disabled_not_flagged_as_enabled(self):
        item = replace(BASE, enabled=False, last_logon_utc=NOW - timedelta(days=120),
                       password_never_expires=True, expires_utc=NOW)
        self.assertEqual(rules(item), [])

    def test_missing_recent_is_not_missing_old(self):
        self.assertEqual(rules(replace(BASE, last_logon_utc=None)), ["missing_logon_evidence"])
        new = replace(BASE, created_utc=NOW - timedelta(days=1), last_logon_utc=None)
        self.assertEqual(rules(new), [])

    def test_future_and_precreation_are_data_quality_not_stale(self):
        self.assertEqual(rules(replace(BASE, last_logon_utc=NOW + timedelta(seconds=1))),
                         ["future_logon_timestamp"])
        self.assertEqual(rules(replace(BASE, last_logon_utc=BASE.created_utc - timedelta(seconds=1))),
                         ["logon_before_creation"])

    def test_data_quality_even_if_disabled(self):
        item = replace(BASE, enabled=False, last_logon_utc=NOW + timedelta(days=1))
        self.assertEqual(rules(item), ["future_logon_timestamp"])

    def test_password_exception_keeps_service_context(self):
        item = replace(BASE, account_kind="service", password_never_expires=True)
        finding = audit_accounts([item], NOW)["findings"][0]
        self.assertEqual(finding["rule"], "password_expiry_exception")
        self.assertEqual(finding["account_kind"], "service")

    def test_timezone_and_naive_rejection(self):
        self.assertEqual(parse_timestamp("2026-12-06T05:30:00+05:30"), NOW)
        with self.assertRaises(ValueError):
            parse_timestamp("2026-12-06T00:00:00")

    def test_duplicate_alias_rejected(self):
        with self.assertRaises(ValueError):
            read_accounts(io.StringIO(csv_text(VALID_ROW, ["LAB-001", *VALID_ROW[1:]])))

    def test_bad_schema_and_bad_boolean(self):
        for data in ("account_id,enabled\nlab-001,true\n",
                     csv_text(VALID_ROW[:-1]), csv_text([*VALID_ROW, "extra"]),
                     csv_text([*VALID_ROW[:2], "yes", *VALID_ROW[3:]])):
            with self.subTest(data=data), self.assertRaises(ValueError):
                read_accounts(io.StringIO(data))

    def test_invalid_policy_and_future_creation(self):
        for kwargs in ({"stale_days": 0}, {"stale_days": True}, {"expiry_window_days": 366}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                audit_accounts([BASE], NOW, **kwargs)
        with self.assertRaises(ValueError):
            audit_accounts([replace(BASE, created_utc=NOW + timedelta(days=1))], NOW)

    def test_tuned_thresholds(self):
        with (ROOT / "fixtures/ad_accounts_synthetic.csv").open(newline="") as handle:
            accounts = read_accounts(handle)
        result = audit_accounts(accounts, NOW, stale_days=120, expiry_window_days=7)
        self.assertEqual(result["summary"]["findings"], 5)
        self.assertNotIn("expiry_due_soon", result["summary"]["findings_by_rule"])

    def test_cli_synthetic_report(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts/ad_account_audit.py"),
             str(ROOT / "fixtures/ad_accounts_synthetic.csv"), "--as-of", "2026-12-06T00:00:00Z"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["summary"]["findings"], 8)

    def test_cli_unreadable_and_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "missing.csv"
            cmd = [sys.executable, str(ROOT / "scripts/ad_account_audit.py"), str(missing),
                   "--as-of", "2026-12-06T00:00:00Z"]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(str(missing), result.stderr)
            missing.write_text(csv_text(), encoding="utf-8")
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["status"], "no_data")


if __name__ == "__main__":
    unittest.main()

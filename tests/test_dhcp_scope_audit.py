import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.dhcp_scope_audit import audit_snapshot


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "dhcp_scope_synthetic.json"
REPORT = ROOT / "fixtures" / "dhcp_scope_report.json"
SCRIPT = ROOT / "scripts" / "dhcp_scope_audit.py"


class DHCPScopeAuditTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def clean(self):
        snapshot = copy.deepcopy(self.snapshot)
        snapshot["leases"] = []
        return snapshot

    def lease(self, alias, address, expiry="2026-12-07T12:00:00Z"):
        return {"client": alias, "address": address, "expires": expiry}

    def codes(self, report):
        return [item["code"] for item in report["findings"]]

    def run_cli(self, path, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(path), *args], capture_output=True, text=True)

    def test_sample_counts_and_findings(self):
        report = audit_snapshot(self.snapshot)
        self.assertEqual(report["status"], "needs_review")
        self.assertEqual(report["pool_addresses"], 10)
        self.assertEqual(report["excluded_slots"], 1)
        self.assertEqual(report["reserved_slots_in_pool"], 1)
        self.assertEqual(report["dynamic_capacity"], 8)
        self.assertEqual(report["lease_records"], 13)
        self.assertEqual(report["unexpired_records"], 12)
        self.assertEqual(report["expired_records"], 1)
        self.assertEqual(report["distinct_unexpired_addresses"], 11)
        self.assertEqual(report["claimed_dynamic_slots"], 7)
        self.assertEqual(report["unclaimed_dynamic_slots"], 1)
        self.assertEqual(report["dynamic_utilization_percent"], 87.5)
        self.assertCountEqual(self.codes(report), [
            "lease_on_excluded_address", "conflicting_active_claims", "lease_outside_pool",
            "lease_outside_usable_subnet", "pool_utilization_high",
        ])
        conflict = next(f for f in report["findings"] if f["code"] == "conflicting_active_claims")
        self.assertEqual(conflict["address"], "192.0.2.8")
        self.assertEqual(conflict["clients"], ["lab-05", "lab-conflict"])

    def test_no_leases_is_valid(self):
        report = audit_snapshot(self.clean())
        self.assertEqual(report["status"], "no_findings")
        self.assertEqual(report["dynamic_utilization_percent"], 0)
        self.assertEqual(report["unclaimed_dynamic_slots"], 8)

    def test_repeat_for_same_client_counts_one_slot(self):
        data = self.clean()
        claim = self.lease("lab-01", "192.0.2.2")
        data["leases"] = [claim, claim.copy()]
        report = audit_snapshot(data)
        self.assertEqual(report["unexpired_records"], 2)
        self.assertEqual(report["claimed_dynamic_slots"], 1)
        self.assertEqual(self.codes(report), [])

    def test_expiry_boundary_and_timezones(self):
        data = self.clean()
        data["leases"] = [
            self.lease("lab-old", "192.0.2.2", "2026-12-07T15:30:00+05:30"),
            self.lease("lab-new", "192.0.2.2", "2026-12-07T15:30:01+05:30"),
        ]
        report = audit_snapshot(data)
        self.assertEqual(report["expired_records"], 1)
        self.assertEqual(report["claimed_dynamic_slots"], 1)
        self.assertEqual(self.codes(report), [])

    def test_distinct_clients_claim_same_ip(self):
        data = self.clean()
        data["leases"] = [self.lease("lab-01", "192.0.2.2"), self.lease("lab-02", "192.0.2.2")]
        report = audit_snapshot(data)
        self.assertEqual(report["claimed_dynamic_slots"], 1)
        self.assertEqual(self.codes(report), ["conflicting_active_claims"])

    def test_warning_threshold_is_inclusive(self):
        data = self.clean()
        data["scope"].update(pool_end="192.0.2.6", excluded_addresses=[], reservations={})
        data["leases"] = [self.lease(f"lab-{n}", f"192.0.2.{n}") for n in range(2, 6)]
        self.assertEqual(self.codes(audit_snapshot(data, 80)), ["pool_utilization_high"])
        self.assertEqual(self.codes(audit_snapshot(data, 81)), [])

    def test_full_pool_remains_flagged_at_100_percent(self):
        data = self.clean()
        data["scope"].update(pool_end="192.0.2.3", excluded_addresses=[], reservations={})
        data["leases"] = [self.lease("lab-01", "192.0.2.2"), self.lease("lab-02", "192.0.2.3")]
        report = audit_snapshot(data, 100)
        self.assertEqual(self.codes(report), ["pool_fully_claimed"])
        self.assertEqual(report["unclaimed_dynamic_slots"], 0)
        self.assertEqual(report["dynamic_utilization_percent"], 100)

    def test_zero_capacity_is_reported_without_division(self):
        data = self.clean()
        data["scope"].update(pool_end="192.0.2.3", excluded_addresses=["192.0.2.2"],
                             reservations={"192.0.2.3": "lab-printer"})
        report = audit_snapshot(data)
        self.assertEqual(self.codes(report), ["no_dynamic_capacity"])
        self.assertEqual(report["dynamic_capacity"], 0)
        self.assertIsNone(report["dynamic_utilization_percent"])

    def test_gateway_must_not_be_dynamically_offered(self):
        data = self.clean()
        data["scope"]["pool_start"] = "192.0.2.1"
        self.assertIn("gateway_in_dynamic_pool", self.codes(audit_snapshot(data)))
        data["scope"]["excluded_addresses"].append("192.0.2.1")
        self.assertEqual(self.codes(audit_snapshot(data)), [])

    def test_gateway_reservation_is_flagged(self):
        data = self.clean()
        data["scope"]["reservations"]["192.0.2.1"] = "lab-device"
        self.assertEqual(self.codes(audit_snapshot(data)), ["gateway_reserved"])

    def test_claims_on_gateway_and_excluded_address(self):
        data = self.clean()
        data["leases"] = [self.lease("lab-gw", "192.0.2.1"), self.lease("lab-static", "192.0.2.4")]
        report = audit_snapshot(data)
        self.assertEqual(self.codes(report), ["lease_on_gateway", "lease_on_excluded_address"])
        self.assertEqual(report["claimed_dynamic_slots"], 0)

    def test_reservations_inside_and_outside_pool(self):
        data = self.clean()
        data["scope"]["reservations"]["192.0.2.13"] = "lab-camera"
        data["leases"] = [self.lease("lab-printer", "192.0.2.5"), self.lease("lab-camera", "192.0.2.13")]
        report = audit_snapshot(data)
        self.assertEqual(report["dynamic_capacity"], 8)
        self.assertEqual(report["claimed_dynamic_slots"], 0)
        self.assertEqual(self.codes(report), [])
        data["leases"][0]["client"] = "lab-other"
        report = audit_snapshot(data)
        self.assertEqual(self.codes(report), ["reservation_mismatch"])
        self.assertEqual(report["findings"][0]["expected_client"], "lab-printer")

    def test_network_broadcast_and_outside_addresses(self):
        data = self.clean()
        data["leases"] = [self.lease("lab-x", address)
                          for address in ("192.0.2.0", "192.0.2.15", "198.51.100.1", "192.0.2.12")]
        report = audit_snapshot(data)
        self.assertEqual(self.codes(report).count("lease_outside_usable_subnet"), 3)
        self.assertIn("lease_outside_pool", self.codes(report))
        self.assertEqual(report["claimed_dynamic_slots"], 0)

    def test_reject_invalid_scope_configuration(self):
        updates = [
            {"network": "2001:db8::/64"}, {"network": "192.0.2.2/28"},
            {"network": "192.0.2.0/31"}, {"pool_start": "192.0.2.12"},
            {"pool_start": "192.0.2.0"}, {"pool_end": "192.0.2.15"},
            {"gateway": "198.51.100.1"}, {"excluded_addresses": ["192.0.2.13"]},
            {"excluded_addresses": ["192.0.2.4", "192.0.2.4"]},
            {"reservations": {"192.0.2.4": "lab-x"}},
            {"reservations": {"198.51.100.1": "lab-x"}},
            {"reservations": {"192.0.2.5": "aa:bb:cc:dd:ee:ff"}},
        ]
        for change in updates:
            with self.subTest(change=change):
                data = self.clean()
                data["scope"].update(change)
                with self.assertRaises(ValueError):
                    audit_snapshot(data)

    def test_reject_invalid_schema_alias_and_lease_address(self):
        for row in ({"client": "lab-x"}, self.lease("aa:bb:cc:dd:ee:ff", "192.0.2.2"),
                    self.lease("lab-x", "2001:db8::1"), self.lease("lab-x", 123)):
            with self.subTest(row=row):
                data = self.clean()
                data["leases"] = [row]
                with self.assertRaises(ValueError):
                    audit_snapshot(data)
        data = self.clean()
        data["scope"]["unexpected"] = "extra"
        with self.assertRaises(ValueError):
            audit_snapshot(data)

    def test_reject_invalid_timestamps_and_policy(self):
        for invalid in ("2026-12-07T10:00:00", "not-a-time", None):
            with self.subTest(invalid=invalid):
                data = self.clean()
                data["as_of"] = invalid
                with self.assertRaises(ValueError):
                    audit_snapshot(data)
                data = self.clean()
                data["leases"] = [self.lease("lab-x", "192.0.2.2", invalid)]
                with self.assertRaises(ValueError):
                    audit_snapshot(data)
        for threshold in (0, 101, 80.5, True):
            with self.assertRaises(ValueError):
                audit_snapshot(self.clean(), threshold)

    def test_large_pool_uses_address_arithmetic(self):
        data = self.clean()
        data["scope"].update(network="10.0.0.0/8", pool_start="10.0.0.2", pool_end="10.255.255.254",
                             gateway="10.0.0.1", excluded_addresses=[], reservations={})
        report = audit_snapshot(data)
        self.assertEqual(report["dynamic_capacity"], 16_777_213)
        self.assertEqual(report["unclaimed_dynamic_slots"], 16_777_213)

    def test_cli_report_is_reproducible_and_threshold_changes(self):
        result = self.run_cli(FIXTURE)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, REPORT.read_text(encoding="utf-8"))
        tuned = self.run_cli(FIXTURE, "--warn-percent", "90")
        self.assertEqual(tuned.returncode, 1, tuned.stderr)
        tuned_report = json.loads(tuned.stdout)
        self.assertEqual(tuned_report["claimed_dynamic_slots"], 7)
        self.assertEqual(len(tuned_report["findings"]), 4)
        self.assertNotIn("pool_utilization_high", self.codes(tuned_report))

    def test_cli_clean_invalid_duplicate_and_missing_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            self.assertEqual(self.run_cli(path).returncode, 2)
            path.write_text(json.dumps(self.clean()), encoding="utf-8")
            self.assertEqual(self.run_cli(path).returncode, 0)
            self.assertEqual(self.run_cli(path, "--warn-percent", "0").returncode, 2)
            path.write_text('{"as_of": 1, "as_of": 2}', encoding="utf-8")
            duplicate = self.run_cli(path)
            self.assertEqual(duplicate.returncode, 2)
            self.assertIn("duplicate JSON", duplicate.stderr)
            path.write_text("not-json", encoding="utf-8")
            result = self.run_cli(path)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")

    def test_simulated_conflict_reassignment_fills_last_slot(self):
        for row in self.snapshot["leases"]:
            if row["client"] == "lab-conflict":
                row["address"] = "192.0.2.11"
        report = audit_snapshot(self.snapshot)
        self.assertEqual(report["claimed_dynamic_slots"], 8)
        self.assertEqual(report["unclaimed_dynamic_slots"], 0)
        self.assertEqual(self.codes(report).count("pool_fully_claimed"), 1)
        self.assertNotIn("conflicting_active_claims", self.codes(report))
        self.assertEqual(len(report["findings"]), 4)


if __name__ == "__main__":
    unittest.main()

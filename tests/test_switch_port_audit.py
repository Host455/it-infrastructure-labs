import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.switch_port_audit import audit_snapshot


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "switch_ports_synthetic.json"
REPORT = ROOT / "fixtures" / "switch_port_report.json"
SCRIPT = ROOT / "scripts" / "switch_port_audit.py"


class SwitchPortAuditTests(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def clean_snapshot(self):
        data = copy.deepcopy(self.sample)
        data["observed"] = []
        for plan in data["baseline"]:
            port = plan.copy()
            port["link_up"] = port.pop("require_link_up")
            data["observed"].append(port)
        return data

    @staticmethod
    def port(data, section, name):
        return next(p for p in data[section] if p["port"] == name)

    @staticmethod
    def codes(data, name=None):
        return [f["code"] for f in audit_snapshot(data)["findings"] if name is None or f["port"] == name]

    @staticmethod
    def cli(path):
        return subprocess.run([sys.executable, str(SCRIPT), str(path)], text=True, capture_output=True)

    def test_sample_counts_and_codes(self):
        result = audit_snapshot(self.sample)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["baseline_ports"], 8)
        self.assertEqual(result["observed_ports"], 8)
        self.assertEqual(result["matched_ports"], 7)
        self.assertEqual(result["matched_ports_without_findings"], 2)
        self.assertEqual(result["finding_count"], 9)
        self.assertCountEqual(self.codes(self.sample), [
            "access_vlan_mismatch", "expected_link_down", "port_mode_mismatch",
            "missing_observation", "unbaselined_port", "admin_state_mismatch",
            "native_vlan_mismatch", "missing_allowed_vlans", "unexpected_allowed_vlans",
        ])

    def test_access_vlan_mismatch_even_with_link_up(self):
        self.assertEqual(self.codes(self.sample, "Gi1/0/1"), ["access_vlan_mismatch"])
        result = next(f for f in audit_snapshot(self.sample)["findings"] if f["port"] == "Gi1/0/1")
        self.assertEqual((result["expected"], result["observed"]), (10, 20))

    def test_expected_link_down(self):
        self.assertEqual(self.codes(self.sample, "Gi1/0/2"), ["expected_link_down"])

    def test_idle_or_intentionally_disabled_ports_are_not_link_failures(self):
        self.assertEqual(self.codes(self.sample, "Gi1/0/3"), [])
        self.assertEqual(self.codes(self.sample, "Gi1/0/4"), [])

    def test_admin_shutdown_has_no_redundant_cable_alert(self):
        self.assertEqual(self.codes(self.sample, "Gi1/0/8"), ["admin_state_mismatch"])

    def test_unexpected_enable_is_detected(self):
        data = self.clean_snapshot()
        self.port(data, "observed", "Gi1/0/4")["admin_up"] = True
        self.assertEqual(self.codes(data, "Gi1/0/4"), ["admin_state_mismatch"])

    def test_mode_mismatch_does_not_compare_inapplicable_vlan_fields(self):
        self.assertEqual(self.codes(self.sample, "Gi1/0/5"), ["port_mode_mismatch"])

    def test_trunk_missing_extra_and_native_vlan(self):
        result = {f["code"]: f for f in audit_snapshot(self.sample)["findings"] if f["port"] == "Gi1/0/24"}
        self.assertEqual(set(result), {"native_vlan_mismatch", "missing_allowed_vlans", "unexpected_allowed_vlans"})
        self.assertEqual(result["missing_allowed_vlans"]["affected_vlans"], [20])
        self.assertEqual(result["unexpected_allowed_vlans"]["affected_vlans"], [1, 30])
        self.assertEqual(result["native_vlan_mismatch"]["expected"], 99)
        self.assertEqual(result["native_vlan_mismatch"]["observed"], 1)

    def test_trunk_list_order_is_irrelevant(self):
        data = self.clean_snapshot()
        self.port(data, "observed", "Gi1/0/24")["allowed_vlans"] = [99, 10, 20]
        self.assertEqual(self.codes(data), [])

    def test_empty_trunk_allowed_list_is_not_missing_input(self):
        data = self.clean_snapshot()
        self.port(data, "observed", "Gi1/0/24")["allowed_vlans"] = []
        result = audit_snapshot(data)
        self.assertEqual(self.codes(data), ["missing_allowed_vlans"])
        self.assertEqual(result["findings"][0]["affected_vlans"], [10, 20, 99])

    def test_corrected_access_and_trunk_reduces_findings(self):
        self.port(self.sample, "observed", "Gi1/0/1")["access_vlan"] = 10
        self.port(self.sample, "observed", "Gi1/0/24").update(native_vlan=99, allowed_vlans=[10, 20, 99])
        self.assertEqual(audit_snapshot(self.sample)["finding_count"], 5)

    def test_clean_snapshot(self):
        result = audit_snapshot(self.clean_snapshot())
        self.assertEqual(result["status"], "no_findings")
        self.assertEqual(result["finding_count"], 0)
        self.assertEqual(result["matched_ports_without_findings"], 8)

    def test_missing_and_unbaselined_ports(self):
        self.assertEqual(self.codes(self.sample, "Gi1/0/6"), ["missing_observation"])
        self.assertEqual(self.codes(self.sample, "Gi1/0/7"), ["unbaselined_port"])

    def test_empty_observation_is_not_clean(self):
        self.sample["observed"] = []
        self.assertEqual(self.codes(self.sample), ["missing_observation"] * 8)

    def test_case_insensitive_port_match_and_duplicate_rejection(self):
        data = self.clean_snapshot()
        data["observed"][0]["port"] = "gi1/0/1"
        self.assertEqual(self.codes(data), [])
        data["observed"].append({**data["observed"][0], "port": "GI1/0/1"})
        with self.assertRaisesRegex(ValueError, "duplicate interface"):
            audit_snapshot(data)

    def test_duplicate_baseline_rejected(self):
        self.sample["baseline"].append(self.sample["baseline"][0].copy())
        with self.assertRaisesRegex(ValueError, "duplicate interface"):
            audit_snapshot(self.sample)

    def test_empty_baseline_rejected(self):
        self.sample["baseline"] = []
        with self.assertRaisesRegex(ValueError, "nonempty"):
            audit_snapshot(self.sample)

    def test_invalid_vlan_values_rejected(self):
        for value in (True, 0, 4095, "10", 10.0):
            with self.subTest(value=value):
                data = self.clean_snapshot()
                data["baseline"][0]["access_vlan"] = value
                with self.assertRaisesRegex(ValueError, "integer between"):
                    audit_snapshot(data)

    def test_vlan_boundaries(self):
        for value in (1, 4094):
            with self.subTest(value=value):
                data = self.clean_snapshot()
                for section in ("baseline", "observed"):
                    data[section][0]["access_vlan"] = value
                self.assertEqual(self.codes(data), [])

    def test_duplicate_and_invalid_trunk_vlans_rejected(self):
        for ids in ([10, 10], [True], "10,20"):
            with self.subTest(ids=ids):
                data = self.clean_snapshot()
                self.port(data, "observed", "Gi1/0/24")["allowed_vlans"] = ids
                with self.assertRaises(ValueError):
                    audit_snapshot(data)

    def test_disabled_link_up_is_inconsistent(self):
        for section, field in (("baseline", "require_link_up"), ("observed", "link_up")):
            with self.subTest(section=section):
                data = self.clean_snapshot()
                self.port(data, section, "Gi1/0/4")[field] = True
                with self.assertRaisesRegex(ValueError, "cannot be true"):
                    audit_snapshot(data)

    def test_bad_schema_rejected(self):
        for change in ("missing", "extra", "mode", "bool", "name"):
            with self.subTest(change=change):
                data = self.clean_snapshot()
                entry = data["observed"][0]
                if change == "missing":
                    del entry["access_vlan"]
                elif change == "extra":
                    entry["native_vlan"] = 1
                elif change == "mode":
                    entry["mode"] = "dynamic"
                elif change == "bool":
                    entry["link_up"] = "true"
                else:
                    entry["port"] = "invalid name"
                with self.assertRaises(ValueError):
                    audit_snapshot(data)

    def test_report_deterministic_and_input_unchanged(self):
        before = copy.deepcopy(self.sample)
        original = audit_snapshot(self.sample)
        self.assertEqual(self.sample, before)
        self.sample["baseline"].reverse()
        self.sample["observed"].reverse()
        self.assertEqual(audit_snapshot(self.sample), original)

    def test_cli_sample_exit_and_saved_report(self):
        completed = self.cli(FIXTURE)
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(completed.stderr, "")
        self.assertEqual(json.loads(completed.stdout), json.loads(REPORT.read_text(encoding="utf-8")))

    def test_cli_clean_exit_and_invalid_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.json"
            path.write_text(json.dumps(self.clean_snapshot()), encoding="utf-8")
            completed = self.cli(path)
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(json.loads(completed.stdout)["status"], "no_findings")
            for bad in ("{", '{"baseline": [], "baseline": [], "observed": []}'):
                path.write_text(bad, encoding="utf-8")
                completed = self.cli(path)
                self.assertEqual(completed.returncode, 2)
                self.assertEqual(completed.stdout, "")
                self.assertIn("Input error:", completed.stderr)
            completed = self.cli(Path(temp) / "missing.json")
            self.assertEqual(completed.returncode, 2)
            self.assertIn("Input error:", completed.stderr)


if __name__ == "__main__":
    unittest.main()

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.service_desk_triage import analyze_snapshot


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "service_desk_tickets_synthetic.json"
REPORT = ROOT / "fixtures" / "service_desk_triage_report.json"
SCRIPT = ROOT / "scripts" / "service_desk_triage.py"
EVAL = "2026-01-15T10:00:00Z"


class ServiceDeskTriageTests(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(FIXTURE.read_text(encoding="utf-8"))

    @staticmethod
    def ticket(**changes):
        result = {
            "id": "LAB-100", "category": "network", "impact": "high", "urgency": "high",
            "opened_at": "2026-01-15T09:50:00Z", "first_response_at": None, "resolved_at": None,
        }
        result.update(changes)
        return result

    @staticmethod
    def snapshot(*tickets, as_of=EVAL):
        return {"as_of": as_of, "tickets": list(tickets)}

    def result(self, *, as_of=EVAL, **changes):
        return analyze_snapshot(self.snapshot(self.ticket(**changes), as_of=as_of))["tickets"][0]

    @staticmethod
    def cli(path, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(path), *args],
            text=True, capture_output=True, cwd=ROOT,
        )

    def test_synthetic_report_counts_and_reproducible_output(self):
        output = analyze_snapshot(self.sample)
        self.assertEqual(output["status"], "needs_review")
        self.assertEqual(output["summary"], {
            "tickets": 6, "awaiting_first_response": 4, "responded_unresolved": 1,
            "resolved": 1, "on_track": 1, "due_soon": 1, "due_now": 1,
            "overdue": 1, "met": 1, "breached": 1,
        })
        self.assertEqual(output["first_response_queue"], ["LAB-001", "LAB-002", "LAB-006", "LAB-003"])
        rows = {row["id"]: row for row in output["tickets"]}
        self.assertEqual(rows["LAB-001"]["sla_margin_seconds"], -300)
        self.assertEqual(rows["LAB-002"]["sla_margin_seconds"], 300)
        self.assertEqual(rows["LAB-005"]["sla_margin_seconds"], -600)
        self.assertEqual(output, json.loads(REPORT.read_text(encoding="utf-8")))

    def test_all_nine_priority_combinations_and_targets(self):
        # Independent expectation for the documented 24x7 training policy.
        expected = {
            "high": [("P1", 15, 5), ("P2", 60, 15), ("P3", 240, 60)],
            "medium": [("P2", 60, 15), ("P3", 240, 60), ("P4", 480, 120)],
            "low": [("P3", 240, 60), ("P4", 480, 120), ("P4", 480, 120)],
        }
        for impact, values in expected.items():
            for urgency, want in zip(("high", "medium", "low"), values):
                with self.subTest(impact=impact, urgency=urgency):
                    row = self.result(impact=impact, urgency=urgency)
                    self.assertEqual((row["priority"], row["target_minutes"], row["warning_minutes"]), want)

    def test_waiting_warning_boundary_and_second_outside(self):
        row = self.result(as_of="2026-01-15T10:00:00Z")
        self.assertEqual((row["sla_state"], row["sla_margin_seconds"]), ("due_soon", 300))
        row = self.result(as_of="2026-01-15T09:59:59Z")
        self.assertEqual((row["sla_state"], row["sla_margin_seconds"]), ("on_track", 301))

    def test_waiting_exact_deadline_and_one_second_overdue(self):
        row = self.result(as_of="2026-01-15T10:05:00Z")
        self.assertEqual((row["sla_state"], row["sla_margin_seconds"]), ("due_now", 0))
        row = self.result(as_of="2026-01-15T10:05:01Z")
        self.assertEqual((row["sla_state"], row["sla_margin_seconds"]), ("overdue", -1))

    def test_response_at_deadline_is_met(self):
        row = self.result(
            as_of="2026-01-15T10:06:00Z", first_response_at="2026-01-15T10:05:00Z",
        )
        self.assertEqual((row["sla_state"], row["first_response_seconds"], row["sla_margin_seconds"]),
                         ("met", 900, 0))
        self.assertEqual(row["lifecycle"], "responded_unresolved")
        self.assertIsNone(row["waiting_seconds"])

    def test_late_response_retains_breach_even_after_closure(self):
        row = self.result(
            as_of="2026-01-15T10:15:00Z", first_response_at="2026-01-15T10:05:01Z",
            resolved_at="2026-01-15T10:10:00Z",
        )
        self.assertEqual((row["sla_state"], row["lifecycle"], row["sla_margin_seconds"]),
                         ("breached", "resolved", -1))
        self.assertIn("historical", row["suggested_next_step"])

    def test_met_response_does_not_imply_resolved(self):
        row = self.result(as_of="2026-01-15T20:00:00Z", first_response_at="2026-01-15T09:51:00Z")
        self.assertEqual(row["lifecycle"], "responded_unresolved")
        self.assertEqual(row["sla_state"], "met")
        self.assertIn("not resolution", row["suggested_next_step"])

    def test_immediate_response_and_resolution_are_valid(self):
        row = self.result(
            first_response_at="2026-01-15T09:50:00Z", resolved_at="2026-01-15T09:50:00Z",
        )
        self.assertEqual((row["lifecycle"], row["first_response_seconds"]), ("resolved", 0))

    def test_offset_normalization_and_date_rollover(self):
        row = self.result(
            as_of="2026-01-15T15:30:00+05:30",
            opened_at="2026-01-14T21:40:00-12:00",
            first_response_at="2026-01-15T04:54:59-05:00",
        )
        self.assertEqual(row["opened_at_utc"], "2026-01-15T09:40:00Z")
        self.assertEqual(row["deadline_utc"], "2026-01-15T09:55:00Z")
        self.assertEqual(row["first_response_at_utc"], "2026-01-15T09:54:59Z")
        self.assertEqual((row["sla_state"], row["sla_margin_seconds"]), ("met", 1))

    def test_as_of_override_and_input_not_mutated(self):
        before = copy.deepcopy(self.sample)
        later = analyze_snapshot(self.sample, as_of_override="2026-01-15T10:06:00Z")
        self.assertEqual(later["as_of_utc"], "2026-01-15T10:06:00Z")
        self.assertEqual(later["summary"]["overdue"], 3)
        self.assertEqual(later["summary"]["breached"], 1)
        self.assertEqual(self.sample, before)

    def test_queue_prioritizes_priority_then_deadline_then_id(self):
        tickets = [
            self.ticket(id="LAB-103", impact="low", urgency="low", opened_at="2026-01-14T10:00:00Z"),
            self.ticket(id="LAB-102"),
            self.ticket(id="LAB-101"),
            self.ticket(id="LAB-104", opened_at="2026-01-15T09:49:00Z"),
            self.ticket(id="LAB-105", first_response_at="2026-01-15T09:51:00Z"),
        ]
        result = analyze_snapshot(self.snapshot(*tickets))
        self.assertEqual(result["first_response_queue"], ["LAB-104", "LAB-101", "LAB-102", "LAB-103"])

    def test_report_is_deterministic_across_ticket_order(self):
        shuffled = copy.deepcopy(self.sample)
        shuffled["tickets"].reverse()
        self.assertEqual(analyze_snapshot(self.sample), analyze_snapshot(shuffled))

    def test_empty_queue(self):
        report = analyze_snapshot(self.snapshot())
        self.assertEqual(report["status"], "no_first_response_risk_detected")
        self.assertEqual(report["summary"]["tickets"], 0)
        self.assertEqual(report["first_response_queue"], [])

    def test_optional_fields_can_be_omitted(self):
        ticket = self.ticket()
        ticket.pop("first_response_at")
        ticket.pop("resolved_at")
        result = analyze_snapshot(self.snapshot(ticket))["tickets"][0]
        self.assertEqual(result["lifecycle"], "awaiting_first_response")
        self.assertIsNone(result["first_response_at_utc"])

    def test_historical_breach_signals_review_without_active_queue(self):
        result = analyze_snapshot(self.snapshot(
            self.ticket(
                opened_at="2026-01-15T09:00:00Z",
                first_response_at="2026-01-15T09:20:00Z",
                resolved_at="2026-01-15T09:30:00Z",
            )
        ))
        self.assertEqual(result["summary"]["breached"], 1)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["first_response_queue"], [])

    def test_bad_root_and_ticket_schema(self):
        for data in (
            [], {"tickets": []}, {"as_of": EVAL, "tickets": "bad"}, {"as_of": EVAL, "tickets": [None]},
            {"as_of": EVAL, "tickets": [{}]}, {"as_of": EVAL, "tickets": [], "customer": "not allowed"},
            self.snapshot(self.ticket(customer="not allowed")),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                analyze_snapshot(data)

    def test_invalid_ids_and_enum_values(self):
        for changes in (
            {"id": "lowercase"}, {"id": "LAB 100"}, {"id": "A" * 33}, {"id": 1},
            {"category": "unknown"}, {"category": []}, {"impact": "urgent"}, {"urgency": None},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                analyze_snapshot(self.snapshot(self.ticket(**changes)))

    def test_duplicate_ids_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate ticket id"):
            analyze_snapshot(self.snapshot(self.ticket(), self.ticket()))

    def test_invalid_or_timezone_naive_timestamps(self):
        for value in (
            None, 1700000000, "2026-01-15T09:50:00", "2026-01-15T09:50Z",
            "2026-02-30T09:50:00Z", "2026-01-15T09:50:00+05:99",
            "2026-01-15T09:50:00-00:00", "2026-01-15T09:50:00.1Z",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                analyze_snapshot(self.snapshot(self.ticket(opened_at=value)))

    def test_impossible_temporal_order_rejected(self):
        for changes in (
            {"opened_at": "2026-01-15T10:00:01Z"},
            {"first_response_at": "2026-01-15T09:49:59Z"},
            {"first_response_at": "2026-01-15T10:00:01Z"},
            {"resolved_at": "2026-01-15T09:59:00Z"},
            {"first_response_at": "2026-01-15T09:52:00Z", "resolved_at": "2026-01-15T09:51:00Z"},
            {"first_response_at": "2026-01-15T09:52:00Z", "resolved_at": "2026-01-15T10:00:01Z"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                analyze_snapshot(self.snapshot(self.ticket(**changes)))

    def test_deadline_overflow_is_validation_error(self):
        with self.assertRaisesRegex(ValueError, "deadline"):
            analyze_snapshot(self.snapshot(
                self.ticket(opened_at="9999-12-31T23:59:59Z"), as_of="9999-12-31T23:59:59Z",
            ))

    def test_cli_fixture_exit_one_and_file_unchanged(self):
        before = FIXTURE.read_bytes()
        result = self.cli(FIXTURE)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout), json.loads(REPORT.read_text(encoding="utf-8")))
        self.assertEqual(FIXTURE.read_bytes(), before)

    def test_cli_clean_exit_zero_and_as_of_override(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "clean.json"
            path.write_text(json.dumps(self.snapshot(
                self.ticket(first_response_at="2026-01-15T09:51:00Z"),
                self.ticket(id="LAB-101", impact="low", urgency="low"),
            )), encoding="utf-8")
            result = self.cli(path, "--as-of", "2026-01-15T10:01:00Z")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "no_first_response_risk_detected")

    def test_cli_malformed_duplicate_key_and_invalid_override_exit_two(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.json"
            for body in ('{broken', '{"a": 1, "a": 2}', '{"as_of": "bad", "tickets": []}'):
                with self.subTest(body=body):
                    path.write_text(body, encoding="utf-8")
                    result = self.cli(path)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("Invalid input", result.stderr)
            result = self.cli(FIXTURE, "--as-of", "2026-01-15T10:00:00")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()

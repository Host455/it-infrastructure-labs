import json
from pathlib import Path
import subprocess
import sys
import unittest

from route_lookup import address, load_snapshot, lookup


ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "sample_routes.json"
SCRIPT = ROOT / "route_lookup.py"


class RouteLookupTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(SAMPLE.read_text(encoding="utf-8"))
        self.routes, self.destinations = load_snapshot(self.data)

    def test_more_specific_route_wins_over_lower_metric(self):
        result = lookup(self.routes, self.destinations[0], set())
        self.assertEqual(result["selected"]["prefix"], "198.51.100.128/25")
        self.assertEqual(result["selected"]["metric"], 100)
        self.assertEqual([r["decision"] for r in result["candidates"]],
                         ["selected", "higher_metric", "less_specific", "less_specific"])

    def test_down_interface_uses_backup_in_same_prefix(self):
        result = lookup(self.routes, self.destinations[0], {"edge-a"})
        self.assertEqual(result["selected"]["interface"], "edge-b")
        self.assertEqual(result["selected"]["prefix"], "198.51.100.128/25")
        self.assertEqual(result["candidates"][0]["decision"], "interface_down")

    def test_broader_route_handles_other_address(self):
        result = lookup(self.routes, self.destinations[1], {"edge-a"})
        self.assertEqual(result["selected"]["prefix"], "198.51.100.0/24")

    def test_active_default_is_used_for_unmatched_address(self):
        result = lookup(self.routes, self.destinations[2], set())
        self.assertEqual(result["selected"]["prefix"], "0.0.0.0/0")

    def test_losing_default_leaves_unmatched_address_without_route(self):
        result = lookup(self.routes, self.destinations[2], {"edge-a"})
        self.assertEqual(result["status"], "no_route")
        self.assertIsNone(result["selected"])
        self.assertEqual(result["candidates"][0]["decision"], "interface_down")

    def test_empty_table_has_no_candidates(self):
        result = lookup([], self.destinations[0], set())
        self.assertEqual(result["status"], "no_route")
        self.assertEqual(result["candidates"], [])

    def test_on_link_route_has_no_gateway(self):
        result = lookup(self.routes, address("203.0.113.1"), set())
        self.assertEqual(result["selected"]["interface"], "edge-b")
        self.assertIsNone(result["selected"]["via"])

    def test_equal_cost_is_reported_without_inventing_a_winner(self):
        self.data["routes"][3]["metric"] = 100
        routes, destinations = load_snapshot(self.data)
        result = lookup(routes, destinations[0], set())
        self.assertEqual(result["status"], "equal_cost")
        self.assertIsNone(result["selected"])
        self.assertEqual([r["decision"] for r in result["candidates"][:2]], ["equal_cost"] * 2)
        self.assertEqual(result, lookup(list(reversed(routes)), destinations[0], set()))

    def test_rejects_invalid_routes(self):
        original = self.data["routes"][0]
        for update in (
            {"prefix": "198.51.100.1/24"}, {"prefix": "::/0"},
            {"via": "2001:db8::1"}, {"interface": "edge a"},
            {"metric": -1}, {"metric": True}, {"metric": 4294967296}, {"extra": 0},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                load_snapshot({**self.data, "routes": [{**original, **update}]})

    def test_rejects_duplicate_route_and_invalid_destinations(self):
        for update in (
            {"routes": self.data["routes"] * 2},
            {"destinations": []},
            {"destinations": ["2001:db8::1"]},
            {"destinations": [1234]},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                load_snapshot({**self.data, **update})

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), str(SAMPLE), *args],
                              capture_output=True, text=True)

    def test_cli_healthy_baseline(self):
        run = self.run_cli()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(len(json.loads(run.stdout)["lookups"]), 3)

    def test_cli_matches_generated_failover_report(self):
        run = self.run_cli("--down", "edge-a")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout, (ROOT / "example_failover.json").read_text(encoding="utf-8"))

    def test_cli_rejects_unknown_interface(self):
        run = self.run_cli("--down", "typo")
        self.assertEqual(run.returncode, 2)
        self.assertIn("does not occur", run.stderr)
        self.assertEqual(run.stdout, "")

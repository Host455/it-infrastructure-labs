"""Offline checks for the AD DNS cache exercise."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from dns_cache import FIXTURE, Query, read_queries, replay, report

HERE = Path(__file__).resolve().parent


def branch(second, owner="locator", rrtype="SRV"):
    return Query(second, "branch", owner, rrtype)


class CacheTests(unittest.TestCase):
    def test_same_zone_different_resolvers(self):
        rows = replay(read_queries(FIXTURE), 30, 300, 120)
        control, affected = [r for r in rows if r.query.second == 35]
        self.assertEqual((control.zone, control.seen, control.source), ("ANSWER", "ANSWER", "zone"))
        self.assertEqual((affected.zone, affected.seen, affected.remaining), ("ANSWER", "NXDOMAIN", 85))

    def test_nxdomain_applies_to_other_types_at_same_owner_only(self):
        rows = replay([branch(0, rrtype="A"), branch(1, "dc", "A"), branch(35)], 30, 300, 120)
        self.assertEqual([r.seen for r in rows], ["NXDOMAIN", "ANSWER", "NXDOMAIN"])
        self.assertEqual(rows[-1].source, "cache")

    def test_nodata_is_type_specific(self):
        rows = replay([branch(5, "dc", "AAAA"), branch(5, "dc", "A"),
                       branch(6, "dc", "AAAA")], 30, 300, 120)
        self.assertEqual([r.seen for r in rows], ["NODATA", "ANSWER", "NODATA"])
        self.assertEqual((rows[-1].source, rows[-1].remaining), ("cache", 119))

    def test_cache_hits_do_not_extend_deadline(self):
        rows = replay([branch(t) for t in (0, 60, 119, 120)], 30, 300, 120)
        self.assertEqual([r.remaining for r in rows], [120, 60, 1, 0])
        self.assertEqual([r.source for r in rows], ["zone", "cache", "cache", "zone"])
        self.assertEqual(rows[-1].seen, "ANSWER")

    def test_ttl_uses_smaller_field_from_first_query(self):
        for ttl, minimum in [(30, 120), (120, 30)]:
            with self.subTest(ttl=ttl):
                rows = replay([branch(t) for t in (12, 41, 42)], 25, ttl, minimum)
                self.assertEqual([r.remaining for r in rows], [30, 1, 0])
                self.assertEqual(rows[-1].seen, "ANSWER")

    def test_zero_ttl_prevents_reuse_even_at_same_second(self):
        rows = replay([branch(0), branch(0), branch(1)], 1, 0, 120)
        self.assertTrue(all(r.source == "zone" for r in rows))
        self.assertEqual(rows[-1].seen, "ANSWER")

    def test_publishing_at_expiry_avoids_recaching(self):
        rows = replay([branch(0), branch(120)], 120, 300, 120)
        self.assertEqual(rows[-1].seen, "ANSWER")

    def test_late_publication_after_second_negative_reply(self):
        queries = read_queries(FIXTURE) + [
            Query(155, "control", "locator", "SRV"), branch(155), branch(239), branch(240)
        ]
        rows = replay(queries, 125, 300, 120)
        self.assertEqual([r.remaining for r in rows[-5:]], [120, 0, 85, 1, 0])
        self.assertEqual([r.seen for r in rows[-4:]], ["ANSWER", "NXDOMAIN", "NXDOMAIN", "ANSWER"])

    def test_agreement_does_not_imply_recovery(self):
        text = report(read_queries(FIXTURE), 125, 300, 120)
        self.assertIn("**0 of 8**", text)
        self.assertIn("at t=120s returned NXDOMAIN", text)
        self.assertIn("expires at t=240s", text)


class InputAndReportTests(unittest.TestCase):
    @staticmethod
    def cli(*args):
        return subprocess.run([sys.executable, str(HERE / "dns_cache.py"), *args],
                              text=True, capture_output=True, check=False)

    def test_reproduce_example(self):
        run = self.cli()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, (HERE / "example.md").read_text(encoding="utf-8"))

    def test_shorter_ttl_changes_observed_recovery(self):
        run = self.cli("--soa-minimum", "45")
        self.assertEqual(run.returncode, 0)
        self.assertIn("**1 of 8**", run.stdout)
        self.assertIn("| 60 | branch | locator SRV | ANSWER | ANSWER | zone | 0 |", run.stdout)

    def test_invalid_timing_returns_usage_error(self):
        for flag, value in [("--publish-at", "-1"), ("--soa-minimum", "1.2"),
                            ("--soa-ttl", "2147483648")]:
            with self.subTest(flag=flag):
                run = self.cli(flag, value)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, "")

    def test_reject_bad_or_unordered_rows(self):
        header = "second,resolver,owner,rrtype\n"
        with TemporaryDirectory() as temp:
            path = Path(temp) / "timeline.csv"
            for data in ["", header, "wrong,header\n", header + "10,branch,dc",
                         header + "0,unknown,dc,A", header + "10,branch,other,A",
                         header + "0,branch,dc,TXT", header + "-1,branch,locator,SRV",
                         header + "5,branch,dc,A\n4,branch,dc,A"]:
                with self.subTest(data=data):
                    path.write_text(data, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        read_queries(path)

    def test_custom_timeline(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "timeline.csv"
            path.write_text("second,resolver,owner,rrtype\n30,branch,locator,SRV\n",
                            encoding="utf-8")
            run = self.cli("--queries", str(path))
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("at t=30s returned ANSWER", run.stdout)
            self.assertNotIn("**control**", run.stdout)


if __name__ == "__main__":
    unittest.main()

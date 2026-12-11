"""Exercise OpenSSL 3 against actual, fictional public X.509 certificates."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import tls_cert_audit as audit

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "fixtures" / "tls_certificates"
ROOT = FIXTURES / "root.pem"
ISSUING = FIXTURES / "issuing.pem"
SERVER = FIXTURES / "server.pem"
CLIENT = FIXTURES / "client-only.pem"
HOST = "web.lab.test"
BASELINE = audit.parse_as_of("2026-12-11T00:00:00Z")


class InputFormatTests(unittest.TestCase):
    def test_zone_offsets_are_normalized(self):
        self.assertEqual(audit.parse_as_of("2026-12-11T05:30:00+05:30"), BASELINE)
        self.assertEqual(audit.iso_time(BASELINE), "2026-12-11T00:00:00Z")

    def test_invalid_and_timezone_naive_timestamps_rejected(self):
        for invalid in (
            "2026-12-11T00:00:00", "2026-12-11", "2026-02-30T00:00:00Z",
            "2026-12-11T00:00:00.5Z", "2026-12-11T00:00:00+99:00",
            "2026-12-11T00:00:00+00:99",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(audit.AuditError):
                audit.parse_as_of(invalid)

    def test_openssl_dates_include_single_digit_days(self):
        self.assertEqual(
            audit.parse_certificate_date("Dec  1 00:00:00 2026 GMT"),
            datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        with self.assertRaises(audit.AuditError):
            audit.parse_certificate_date("Not a certificate date")

    def test_invalid_expected_hostnames_are_rejected(self):
        for invalid in (
            "", "https://web.lab.test", "web.lab.test:443", "192.0.2.10", "::1",
            "*.lab.test", "web..lab.test", "web.lab.test.", "-web.lab.test",
            "web_.lab.test", "a" * 64 + ".test", "雪.test",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(audit.AuditError):
                audit.normalize_hostname(invalid)
        self.assertEqual(audit.normalize_hostname("WEB.LAB.TEST"), HOST)

    def test_missing_openssl_is_an_input_tool_error(self):
        with patch.object(audit.shutil, "which", return_value=None):
            with self.assertRaisesRegex(audit.AuditError, "not found"):
                audit.require_openssl()

    def test_openssl_timeout_is_not_a_certificate_finding(self):
        with patch.object(audit.subprocess, "run", side_effect=subprocess.TimeoutExpired("openssl", 10)):
            with self.assertRaisesRegex(audit.AuditError, "timed out"):
                audit.run_openssl("openssl", ["version"])

    def test_unknown_tool_failure_is_not_confused_with_chain_failure(self):
        with patch.object(audit, "run_openssl", return_value=subprocess.CompletedProcess(
            args=[], returncode=1, stdout=b"", stderr=b"tool option invalid"
        )):
            with self.assertRaisesRegex(audit.AuditError, "did not complete"):
                audit.verify("openssl", [], SERVER)


class CertificateIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.openssl = audit.require_openssl()
        except audit.AuditError as exc:
            raise unittest.SkipTest(f"OpenSSL 3 integration tests require its CLI: {exc}")

    def check(self, cert=SERVER, ca=ROOT, chain=ISSUING, host=HOST, when=BASELINE, warn_days=30):
        return audit.audit_certificate(cert, ca, chain, host, when, warn_days, binary=self.openssl)

    def test_healthy_three_level_chain(self):
        report = self.check()
        self.assertEqual(report["result"], "pass")
        self.assertEqual(report["chain_and_server_purpose"], {"status": "pass", "errors": []})
        self.assertEqual(report["hostname_verification"], {"status": "pass", "errors": []})
        self.assertEqual(report["leaf_validity"]["seconds_remaining"], 52 * 86400)
        self.assertEqual(report["findings"], [])

    def test_missing_intermediate_fails_and_hostname_not_checked(self):
        report = self.check(chain=None)
        self.assertEqual(report["leaf_validity"]["status"], "valid")
        self.assertEqual(report["chain_and_server_purpose"]["status"], "fail")
        self.assertIn(20, [e["code"] for e in report["chain_and_server_purpose"]["errors"]])
        self.assertEqual(report["hostname_verification"]["status"], "not_checked")
        self.assertEqual(report["result"], "review")

    def test_hostname_mismatch_can_occur_after_valid_chain(self):
        report = self.check(host="other.lab.test")
        self.assertEqual(report["chain_and_server_purpose"]["status"], "pass")
        self.assertEqual(report["hostname_verification"]["status"], "fail")
        self.assertIn(62, [e["code"] for e in report["hostname_verification"]["errors"]])
        self.assertEqual(report["findings"], ["hostname_verification_failed"])

    def test_renewal_window_is_inclusive_but_chain_still_passes(self):
        when = audit.parse_as_of("2027-01-02T00:00:00Z")
        report = self.check(when=when)
        self.assertEqual(report["leaf_validity"]["seconds_remaining"], 30 * 86400)
        self.assertEqual(report["leaf_validity"]["status"], "renewal_due")
        self.assertEqual(report["hostname_verification"]["status"], "pass")
        self.assertEqual(report["findings"], ["leaf_renewal_due"])
        self.assertEqual(report["result"], "review")

    def test_one_second_outside_renewal_window(self):
        when = audit.parse_as_of("2027-01-02T00:00:00Z") - timedelta(seconds=1)
        self.assertEqual(self.check(when=when)["leaf_validity"]["status"], "valid")

    def test_zero_warning_days_does_not_mark_unexpired_leaf(self):
        when = audit.parse_as_of("2027-01-31T23:59:59Z")
        self.assertEqual(self.check(when=when, warn_days=0)["result"], "pass")

    def test_at_exact_expiry_openssl_rejects_leaf(self):
        report = self.check(when=audit.parse_as_of("2027-02-01T00:00:00Z"))
        self.assertEqual(report["leaf_validity"]["seconds_remaining"], 0)
        self.assertEqual(report["leaf_validity"]["status"], "expired")
        self.assertIn(10, [e["code"] for e in report["chain_and_server_purpose"]["errors"]])

    def test_expired_leaf_remains_expired_with_warning_disabled(self):
        report = self.check(when=audit.parse_as_of("2027-02-02T00:00:00Z"), warn_days=0)
        self.assertEqual(report["leaf_validity"]["seconds_remaining"], -86400)
        self.assertEqual(report["result"], "review")
        self.assertIn("leaf_expired", report["findings"])

    def test_not_yet_valid_leaf(self):
        report = self.check(when=audit.parse_as_of("2026-11-30T00:00:00Z"))
        self.assertEqual(report["leaf_validity"]["status"], "not_yet_valid")
        self.assertIn(9, [e["code"] for e in report["chain_and_server_purpose"]["errors"]])

    def test_at_not_before_leaf_is_accepted(self):
        report = self.check(when=audit.parse_as_of("2026-12-01T00:00:00Z"))
        self.assertEqual(report["result"], "pass")

    def test_client_only_certificate_rejected_for_server_purpose(self):
        report = self.check(cert=CLIENT)
        self.assertEqual(report["leaf_validity"]["status"], "valid")
        self.assertEqual(report["chain_and_server_purpose"]["status"], "fail")
        self.assertIn(26, [e["code"] for e in report["chain_and_server_purpose"]["errors"]])

    def test_missing_trust_anchor_does_not_fall_back_to_system_trust(self):
        # The intermediate alone cannot build a chain to the omitted root.
        report = self.check(ca=ISSUING, chain=None)
        self.assertEqual(report["chain_and_server_purpose"]["status"], "fail")
        self.assertEqual(report["hostname_verification"]["status"], "not_checked")

    def test_pem_bundle_can_contain_multiple_public_certificates(self):
        with tempfile.TemporaryDirectory() as directory:
            ca = Path(directory) / "bundle.pem"
            ca.write_bytes(ROOT.read_bytes() + ISSUING.read_bytes())
            self.assertEqual(self.check(ca=ca, chain=None)["result"], "pass")

    def test_crlf_pem_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            cert = Path(directory) / "crlf.pem"
            cert.write_bytes(SERVER.read_bytes().replace(b"\n", b"\r\n"))
            self.assertEqual(self.check(cert=cert)["result"], "pass")

    def test_malformed_x509_leaf_is_an_input_error(self):
        with tempfile.TemporaryDirectory() as directory:
            cert = Path(directory) / "bad.pem"
            cert.write_bytes(b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
            with self.assertRaisesRegex(audit.AuditError, "invalid X.509"):
                self.check(cert=cert)

    def test_malformed_ca_even_after_valid_cert_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            ca = Path(directory) / "bundle.pem"
            ca.write_bytes(ROOT.read_bytes() + b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
            with self.assertRaisesRegex(audit.AuditError, "trust contains invalid X.509"):
                self.check(ca=ca)

    def test_non_certificate_pem_marker_rejected_without_echoing_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            cert = Path(directory) / "combined.pem"
            # This is a deliberately invalid textual placeholder, not a key.
            cert.write_bytes(SERVER.read_bytes() + b"-----BEGIN PRIVATE KEY-----\nTEST-NOT-A-KEY\n-----END PRIVATE KEY-----\n")
            with self.assertRaisesRegex(audit.AuditError, "only public CERTIFICATE"):
                self.check(cert=cert)

    def test_leaf_file_must_contain_exactly_one_certificate(self):
        with tempfile.TemporaryDirectory() as directory:
            cert = Path(directory) / "two.pem"
            cert.write_bytes(SERVER.read_bytes() + ISSUING.read_bytes())
            with self.assertRaisesRegex(audit.AuditError, "exactly one leaf"):
                self.check(cert=cert)

    def test_empty_chain_input_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            chain = Path(directory) / "empty.pem"
            chain.write_bytes(b"")
            with self.assertRaisesRegex(audit.AuditError, "chain must contain"):
                self.check(chain=chain)

    def test_size_and_certificate_count_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "too-much.pem"
            path.write_bytes(b" " * (audit.MAX_PEM_BYTES + 1))
            with self.assertRaisesRegex(audit.AuditError, "size limit"):
                self.check(ca=path)
            path.write_bytes(ROOT.read_bytes() * (audit.MAX_BUNDLE_CERTS + 1))
            with self.assertRaisesRegex(audit.AuditError, "count limit"):
                self.check(ca=path)

    def test_naive_and_subsecond_programmatic_times_rejected(self):
        with self.assertRaisesRegex(audit.AuditError, "timezone and whole seconds"):
            self.check(when=datetime(2026, 12, 11))
        with self.assertRaisesRegex(audit.AuditError, "timezone and whole seconds"):
            self.check(when=BASELINE.replace(microsecond=1))

    def test_warning_range_is_validated(self):
        for days in (-1, 3651, True, 2.5):
            with self.subTest(days=days), self.assertRaises(audit.AuditError):
                self.check(warn_days=days)

    def test_cli_exit_codes_json_and_no_local_path_leak(self):
        command = [
            sys.executable, str(REPO / "scripts" / "tls_cert_audit.py"), "check",
            "--cert", str(SERVER), "--ca", str(ROOT), "--chain", str(ISSUING),
            "--as-of", "2026-12-11T00:00:00Z",
        ]
        healthy = subprocess.run([*command, "--hostname", HOST], capture_output=True, text=True, check=False)
        self.assertEqual(healthy.returncode, 0)
        self.assertEqual(json.loads(healthy.stdout)["result"], "pass")
        wrong = subprocess.run([*command, "--hostname", "other.lab.test"], capture_output=True, text=True, check=False)
        self.assertEqual(wrong.returncode, 1)
        self.assertEqual(json.loads(wrong.stdout)["result"], "review")
        self.assertNotIn(str(REPO), wrong.stdout + wrong.stderr)
        invalid = subprocess.run([*command, "--hostname", "https://invalid.test"], capture_output=True, text=True, check=False)
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(invalid.stdout, "")
        self.assertIn("input/tool error", invalid.stderr)

    def test_demo_matrix_matches_committed_example(self):
        actual = audit.demo(self.openssl)
        self.assertTrue(actual["all_expected"])
        self.assertEqual(len(actual["cases"]), 7)
        expected = json.loads((REPO / "fixtures" / "tls_certificate_demo_report.json").read_text())
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()

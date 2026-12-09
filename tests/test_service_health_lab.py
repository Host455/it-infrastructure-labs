"""Live loopback tests plus deterministic error-path and CLI tests."""

from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.service_health_lab import BODY_LIMIT, check_health, demo, make_server, probe, running_server


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/service_health_lab.py"
REPORT = ROOT / "fixtures/service_health_demo_report.json"


@contextmanager
def responder(status, body, *, length=None, redirect=False):
    """An intentionally different synthetic service, bound only to loopback."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            requests.append(self.path)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body) if length is None else length))
            if redirect:
                self.send_header("Location", "http://example.invalid/never-follow")
            self.end_headers()
            self.wfile.write(body)

    with running_server(ThreadingHTTPServer(("127.0.0.1", 0), Handler)) as server:
        yield server.server_port, requests


def cli(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=ROOT, capture_output=True, text=True, timeout=10
    )


class LocalServiceTests(unittest.TestCase):
    def test_default_server_is_ready_and_loopback_only(self):
        with running_server(make_server(0)) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertEqual(check_health(server.server_port), {
                "status": "checks_passed",
                "checks": {
                    "live": {"state": "ok", "http_status": 200},
                    "ready": {"state": "ok", "http_status": 200},
                },
            })

    def test_marker_recovery_and_recurrence_without_restart(self):
        with TemporaryDirectory() as folder:
            marker = Path(folder) / "ready"
            with running_server(make_server(0, marker)) as server:
                port = server.server_port
                before = check_health(port)
                self.assertEqual(before["status"], "live_not_ready")
                self.assertEqual(before["checks"]["live"], {"state": "ok", "http_status": 200})
                self.assertEqual(before["checks"]["ready"], {"state": "not_ready", "http_status": 503})
                marker.touch()
                self.assertEqual(check_health(port)["status"], "checks_passed")
                marker.unlink()
                self.assertEqual(check_health(port)["status"], "live_not_ready")

    def test_a_directory_does_not_count_as_a_marker_file(self):
        with TemporaryDirectory() as folder:
            with running_server(make_server(0, Path(folder))) as server:
                self.assertEqual(check_health(server.server_port, "ready")["status"], "not_ready")

    def test_live_only_does_not_claim_readiness(self):
        with TemporaryDirectory() as folder:
            with running_server(make_server(0, Path(folder) / "absent")) as server:
                self.assertEqual(check_health(server.server_port, "live"), {
                    "status": "checks_passed", "checks": {"live": {"state": "ok", "http_status": 200}}
                })

    def test_unknown_path_returns_404(self):
        with running_server(make_server(0)) as server:
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                connection.request("GET", "/unrecognized")
                with connection.getresponse() as response:
                    self.assertEqual(response.status, 404)
                    self.assertEqual(response.read(), b"not-found\n")
            finally:
                connection.close()

    def test_connection_refused_is_distinct_from_http_503(self):
        # Reserve an ephemeral IPv4 port but deliberately do not listen on it.
        # This is a lab-created socket, not a scan of arbitrary local ports.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reserved:
            reserved.bind(("127.0.0.1", 0))
            report = check_health(reserved.getsockname()[1])
            self.assertEqual(report["status"], "connection_refused")
            for result in report["checks"].values():
                self.assertEqual(result, {"state": "connection_refused", "http_status": None})

    def test_http_200_with_wrong_body_is_not_healthy(self):
        with responder(200, b"another-service\n") as (port, _):
            self.assertEqual(probe(port, "ready"), {"state": "unexpected_response", "http_status": 200})
            self.assertEqual(check_health(port)["status"], "needs_review")

    def test_http_503_wrong_body_is_not_the_expected_lab_dependency_signal(self):
        with responder(503, b"maintenance\n") as (port, _):
            self.assertEqual(probe(port, "ready"), {"state": "unexpected_response", "http_status": 503})

    def test_http_500_is_reported_as_http_error(self):
        with responder(500, b"synthetic-error\n") as (port, _):
            self.assertEqual(probe(port, "live"), {"state": "http_error", "http_status": 500})

    def test_redirects_are_not_followed(self):
        with responder(302, b"", redirect=True) as (port, requests):
            self.assertEqual(probe(port, "ready"), {"state": "http_error", "http_status": 302})
            self.assertEqual(requests, ["/ready"])

    def test_truncated_response_cannot_pass_on_matching_prefix(self):
        with responder(200, b"ready\n", length=12) as (port, _):
            self.assertEqual(probe(port, "ready"), {"state": "unexpected_response", "http_status": 200})

    def test_large_response_without_length_is_bounded(self):
        # Simulate an HTTP response with no known length. The code must cap the read.
        with patch("scripts.service_health_lab.http.client.HTTPConnection") as factory:
            response = factory.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.length = None
            response.read.return_value = b"x" * (BODY_LIMIT + 1)
            self.assertEqual(probe(18080, "ready"), {"state": "unexpected_response", "http_status": 200})
            response.read.assert_called_once_with(BODY_LIMIT + 1)
            factory.assert_called_once_with("127.0.0.1", 18080, timeout=2.0)
            factory.return_value.close.assert_called_once()

    def test_timeout_has_no_raw_exception_detail(self):
        with patch("scripts.service_health_lab.http.client.HTTPConnection") as factory:
            factory.return_value.request.side_effect = TimeoutError("synthetic timeout detail")
            self.assertEqual(probe(18080, "live", 0.2), {"state": "timeout", "http_status": None})
            factory.return_value.close.assert_called_once()

    def test_bad_http_protocol_is_distinct(self):
        with patch("scripts.service_health_lab.http.client.HTTPConnection") as factory:
            factory.return_value.getresponse.side_effect = http.client.BadStatusLine("synthetic bad status")
            self.assertEqual(probe(18080, "live"), {"state": "protocol_error", "http_status": None})
            factory.return_value.close.assert_called_once()

    def test_other_socket_error_is_distinct(self):
        with patch("scripts.service_health_lab.http.client.HTTPConnection") as factory:
            factory.return_value.request.side_effect = OSError("synthetic socket error")
            self.assertEqual(probe(18080, "ready"), {"state": "connection_error", "http_status": None})
            factory.return_value.close.assert_called_once()

    def test_invalid_endpoint_is_rejected_without_a_connection(self):
        with patch("scripts.service_health_lab.http.client.HTTPConnection") as factory:
            with self.assertRaises(ValueError):
                probe(18080, "not-a-lab-endpoint")
            factory.assert_not_called()


class CliTests(unittest.TestCase):
    def test_demo_matches_the_generated_fixture(self):
        result = cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, REPORT.read_text(encoding="utf-8"))
        self.assertTrue(json.loads(result.stdout)["expected_transition"])
        self.assertEqual(demo(), json.loads(result.stdout))

    def test_check_exit_codes_and_selection_against_a_live_listener(self):
        with TemporaryDirectory() as folder:
            marker = Path(folder) / "ready"
            with running_server(make_server(0, marker)) as server:
                args = ("check", "--port", str(server.server_port))
                before = cli(*args)
                self.assertEqual(before.returncode, 1)
                self.assertEqual(json.loads(before.stdout)["status"], "live_not_ready")
                ready_only = cli(*args, "--endpoint", "ready")
                self.assertEqual(ready_only.returncode, 1)
                self.assertEqual(json.loads(ready_only.stdout)["status"], "not_ready")
                marker.touch()
                after = cli(*args)
                self.assertEqual(after.returncode, 0)
                self.assertEqual(json.loads(after.stdout)["status"], "checks_passed")

    def test_invalid_port_arguments_return_2(self):
        for value in ("0", "65536", "not-a-port"):
            with self.subTest(value=value):
                self.assertEqual(cli("check", "--port", value).returncode, 2)

    def test_invalid_timeout_arguments_return_2(self):
        for value in ("0", "-1", "nan", "inf", "11", "invalid"):
            with self.subTest(value=value):
                self.assertEqual(cli("check", "--timeout=" + value).returncode, 2)

    def test_serve_bind_conflict_does_not_modify_existing_listener(self):
        with running_server(make_server(0)) as server:
            result = cli("serve", "--port", str(server.server_port))
            self.assertEqual(result.returncode, 2)
            self.assertIn("Could not start", result.stderr)
            self.assertEqual(check_health(server.server_port)["status"], "checks_passed")


if __name__ == "__main__":
    unittest.main()

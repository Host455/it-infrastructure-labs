"""Loopback-only HTTP liveness/readiness lab and read-only probe (Python 3.10+)."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread


EXPECTED_BODIES = {"live": b"live\n", "ready": b"ready\n"}
NOT_READY_BODY = b"not-ready\n"
BODY_LIMIT = 64


def make_server(port: int, ready_file: Path | None = None) -> ThreadingHTTPServer:
    """Bind only to IPv4 loopback; the marker simulates a ready dependency."""

    class DemoHandler(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            # No request paths, client identifiers or raw access logs.
            pass

        def do_GET(self):
            if self.path == "/live":
                status, body = 200, EXPECTED_BODIES["live"]
            elif self.path == "/ready":
                try:
                    ready = ready_file is None or ready_file.is_file()
                except OSError:
                    ready = False
                status, body = (
                    (200, EXPECTED_BODIES["ready"]) if ready else (503, NOT_READY_BODY)
                )
            else:
                status, body = 404, b"not-found\n"

            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer(("127.0.0.1", port), DemoHandler)


@contextmanager
def running_server(server: ThreadingHTTPServer):
    """Run an already bound lab listener on a thread, then close it reliably."""
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def probe(port: int, endpoint: str, timeout: float = 2.0) -> dict:
    """One GET request to a fixed loopback endpoint; never follow redirects."""
    if endpoint not in EXPECTED_BODIES:
        raise ValueError("endpoint must be live or ready")

    # http.client connects directly; it does not consult HTTP proxy variables.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    http_status = None
    try:
        connection.request("GET", "/" + endpoint, headers={"Connection": "close"})
        with connection.getresponse() as response:
            http_status = response.status
            if http_status == 200:
                expected = EXPECTED_BODIES[endpoint]
                matched_state = "ok"
            elif http_status == 503 and endpoint == "ready":
                expected = NOT_READY_BODY
                matched_state = "not_ready"
            else:
                return {"state": "http_error", "http_status": http_status}

            # Require this lab's exact response, not just a successful TCP/HTTP code.
            # An inconsistent declared length must not make a truncated response pass.
            if response.length is not None and response.length != len(expected):
                return {"state": "unexpected_response", "http_status": http_status}
            # Do not output the response body or read an unbounded body into memory.
            body = response.read(BODY_LIMIT + 1)
            state = matched_state if body == expected else "unexpected_response"
    except ConnectionRefusedError:
        state = "connection_refused"
    except TimeoutError:
        state = "timeout"
    except http.client.HTTPException:
        state = "protocol_error"
    except OSError:
        state = "connection_error"
    finally:
        connection.close()

    # Report only standardized observations, not exception strings or local paths.
    return {"state": state, "http_status": http_status}


def check_health(port: int, endpoint: str = "all", timeout: float = 2.0) -> dict:
    endpoints = ("live", "ready") if endpoint == "all" else (endpoint,)
    checks = {name: probe(port, name, timeout) for name in endpoints}
    states = {name: result["state"] for name, result in checks.items()}

    if all(state == "ok" for state in states.values()):
        status = "checks_passed"
    elif states == {"live": "ok", "ready": "not_ready"}:
        status = "live_not_ready"
    elif states == {"ready": "not_ready"}:
        status = "not_ready"
    elif all(state == "connection_refused" for state in states.values()):
        status = "connection_refused"
    else:
        status = "needs_review"
    return {"status": status, "checks": checks}


def demo() -> dict:
    """Actually exercise both readiness states on an ephemeral loopback port."""
    with TemporaryDirectory(prefix="service-health-lab-") as directory:
        marker = Path(directory) / "ready"
        with running_server(make_server(0, marker)) as server:
            before = check_health(server.server_port)
            marker.touch()  # Only the empty marker in our own disposable directory.
            after = check_health(server.server_port)

    return {
        "before": before,
        "after": after,
        "expected_transition": (
            before["status"] == "live_not_ready" and after["status"] == "checks_passed"
        ),
    }


def port_number(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be an integer") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def timeout_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a number") from exc
    if not math.isfinite(seconds) or not 0 < seconds <= 10:
        raise argparse.ArgumentTypeError("timeout must be greater than 0 and at most 10 seconds")
    return seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the local demo listener")
    serve.add_argument("--port", type=port_number, default=18080)
    serve.add_argument("--ready-file", type=Path, help="optional empty lab dependency marker")
    check = commands.add_parser("check", help="perform read-only HTTP check(s)")
    check.add_argument("--port", type=port_number, default=18080)
    check.add_argument("--endpoint", choices=("all", "live", "ready"), default="all")
    check.add_argument("--timeout", type=timeout_seconds, default=2.0)
    commands.add_parser("demo", help="run and report the local before/after exercise")
    args = parser.parse_args(argv)

    if args.command == "serve":
        try:
            with make_server(args.port, args.ready_file) as server:
                print(f"Demo listener: http://127.0.0.1:{server.server_port}", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
        except OSError:
            print("Could not start the demo listener; check the chosen local port.", file=sys.stderr)
            return 2
        return 0

    if args.command == "check":
        report = check_health(args.port, args.endpoint, args.timeout)
        code = 0 if report["status"] == "checks_passed" else 1
    else:
        try:
            report = demo()
        except OSError:
            print("Could not run the local demo (listener or temporary-directory setup failed).", file=sys.stderr)
            return 2
        code = 0 if report["expected_transition"] else 1
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

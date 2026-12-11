#!/usr/bin/env python3
"""Offline X.509 server-certificate triage using an explicit OpenSSL trust bundle.

This learning tool never makes a network connection or changes a trust store.
It accepts certificate-only PEM files, not private keys.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

UTC = timezone.utc
MAX_PEM_BYTES = 256 * 1024
MAX_BUNDLE_CERTS = 16
SECONDS_PER_DAY = 86400
PEM_CERT = re.compile(
    rb"-----BEGIN CERTIFICATE-----\r?\n(?:[A-Za-z0-9+/=]+\r?\n)+"
    rb"-----END CERTIFICATE-----"
)
DNS_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
ISO_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})")
OPENSSL_DATE = re.compile(
    r"([A-Z][a-z]{2}) +([0-9]{1,2}) ([0-9]{2}):([0-9]{2}):([0-9]{2}) ([0-9]{4}) GMT"
)
MONTHS = {name: idx for idx, name in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1
)}
VERIFY_ERROR = re.compile(r"error (\d+) at (\d+) depth lookup:")
ERROR_LABELS = {
    2: "unable to get issuer certificate",
    7: "certificate signature verification failed",
    9: "certificate is not yet valid",
    10: "certificate has expired",
    18: "self-signed leaf certificate is not trusted",
    19: "self-signed certificate in the chain is not trusted",
    20: "unable to get local issuer certificate",
    21: "unable to verify the first certificate",
    24: "issuer public key is unavailable",
    25: "path length constraint exceeded",
    26: "unsuitable certificate purpose",
    27: "certificate not trusted",
    28: "certificate rejected",
    32: "issuer lacks certificate-signing key usage",
    62: "hostname mismatch",
    79: "invalid CA certificate",
}


class AuditError(ValueError):
    """Invalid input, unavailable tool or verification that could not be performed."""


def parse_as_of(value: str) -> datetime:
    """Parse one whole-second timestamp with an explicit zone."""
    if not isinstance(value, str) or not ISO_TIME.fullmatch(value):
        raise AuditError("as-of must be YYYY-MM-DDTHH:MM:SSZ or include a numeric UTC offset")
    if not value.endswith("Z") and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise AuditError("invalid as-of UTC offset")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise AuditError("invalid as-of timestamp") from exc


def iso_time(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_certificate_date(value: str) -> datetime:
    """Parse OpenSSL's default English GMT output without relying on system locale."""
    match = OPENSSL_DATE.fullmatch(value)
    if not match or match[1] not in MONTHS:
        raise AuditError("unrecognized OpenSSL certificate date")
    try:
        return datetime(
            int(match[6]), MONTHS[match[1]], int(match[2]),
            int(match[3]), int(match[4]), int(match[5]), tzinfo=UTC
        )
    except ValueError as exc:
        raise AuditError("invalid certificate date") from exc


def normalize_hostname(hostname: str) -> str:
    if not isinstance(hostname, str) or not 1 <= len(hostname) <= 253:
        raise AuditError("hostname must be an ASCII DNS name (not a URL or IP address)")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise AuditError("IP address matching is not implemented; use a DNS name")
    if not all(DNS_LABEL.fullmatch(label) for label in hostname.split(".")):
        raise AuditError("hostname must contain valid ASCII DNS labels without wildcards or a trailing dot")
    return hostname.lower()


def read_public_bundle(path: Path, label: str, *, exactly_one: bool = False) -> list[bytes]:
    """Only bounded certificate PEM blocks are allowed; reject keys and other content."""
    try:
        if not path.is_file():
            raise AuditError(f"{label} must be a regular certificate PEM file")
        with path.open("rb") as handle:
            raw = handle.read(MAX_PEM_BYTES + 1)
    except OSError as exc:
        raise AuditError(f"cannot read {label} certificate file") from exc
    if len(raw) > MAX_PEM_BYTES:
        raise AuditError(f"{label} exceeds the certificate bundle size limit")
    blocks = []
    previous_end = 0
    for match in PEM_CERT.finditer(raw):
        if raw[previous_end:match.start()].strip():
            raise AuditError(f"{label} must contain only public CERTIFICATE PEM blocks")
        blocks.append(match.group().replace(b"\r\n", b"\n") + b"\n")
        previous_end = match.end()
    if raw[previous_end:].strip() or not blocks:
        raise AuditError(f"{label} must contain only public CERTIFICATE PEM blocks")
    if len(blocks) > MAX_BUNDLE_CERTS:
        raise AuditError(f"{label} exceeds the certificate count limit")
    if exactly_one and len(blocks) != 1:
        raise AuditError(f"{label} must contain exactly one leaf certificate")
    return blocks


def run_openssl(binary: str, args: list[str], data: bytes | None = None) -> subprocess.CompletedProcess:
    """No shell, no network, no untrusted environment-variable values in output."""
    stdin = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    try:
        return subprocess.run(
            [binary, *args], **stdin, capture_output=True, timeout=10,
            env={"LC_ALL": "C", "TZ": "UTC"}, check=False
        )
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise AuditError("OpenSSL execution failed or timed out") from exc


def require_openssl() -> str:
    binary = shutil.which("openssl")
    if not binary:
        raise AuditError("OpenSSL 3.x or newer is required and was not found on PATH")
    binary = str(Path(binary).resolve())
    result = run_openssl(binary, ["version"])
    version = re.match(rb"OpenSSL (\d+)\.", result.stdout)
    if result.returncode != 0 or not version or int(version[1]) < 3:
        raise AuditError("OpenSSL 3.x or newer is required (LibreSSL is not supported)")
    return binary


def x509_dates(binary: str, block: bytes) -> tuple[datetime, datetime]:
    result = run_openssl(binary, ["x509", "-inform", "PEM", "-noout", "-dates"], block)
    if result.returncode != 0:
        raise AuditError("leaf contains invalid X.509 certificate data")
    fields = dict(line.split("=", 1) for line in result.stdout.decode("ascii", errors="replace").splitlines() if "=" in line)
    if "notBefore" not in fields or "notAfter" not in fields:
        raise AuditError("certificate validity dates could not be read")
    start = parse_certificate_date(fields["notBefore"])
    end = parse_certificate_date(fields["notAfter"])
    if end <= start:
        raise AuditError("leaf validity period must have a positive duration")
    return start, end


def validate_bundle(binary: str, blocks: list[bytes], label: str) -> None:
    for block in blocks:
        result = run_openssl(binary, ["x509", "-inform", "PEM", "-noout"], block)
        if result.returncode != 0:
            raise AuditError(f"{label} contains invalid X.509 certificate data")


def validity_status(
    not_before: datetime, not_after: datetime, as_of: datetime, warning_days: int
) -> str:
    # OpenSSL rejects notAfter at equality; the renewal window is inclusive.
    if as_of < not_before:
        return "not_yet_valid"
    if as_of >= not_after:
        return "expired"
    if (not_after - as_of).total_seconds() <= warning_days * SECONDS_PER_DAY:
        return "renewal_due"
    return "valid"


def verify(binary: str, flags: list[str], leaf: Path) -> dict[str, Any]:
    result = run_openssl(binary, ["verify", *flags, str(leaf)])
    if result.returncode == 0:
        return {"status": "pass", "errors": []}
    # Do not copy stdout/stderr wholesale: certificate subjects and local paths
    # may contain information that is not appropriate for a public portfolio.
    errors = []
    for match in VERIFY_ERROR.finditer((result.stderr + b"\n" + result.stdout).decode("ascii", errors="replace")):
        code, depth = int(match[1]), int(match[2])
        finding = {"code": code, "depth": depth, "description": ERROR_LABELS.get(code, "other OpenSSL verification error")}
        if finding not in errors:
            errors.append(finding)
    if not errors:
        raise AuditError("OpenSSL verification did not complete; check tool availability and inputs")
    return {"status": "fail", "errors": errors}


def audit_certificate(
    cert: Path,
    ca: Path,
    chain: Path | None,
    hostname: str,
    as_of: datetime,
    warn_days: int = 30,
    *,
    binary: str | None = None,
) -> dict[str, Any]:
    """Evaluate one TLS server certificate offline, against caller-specified trust."""
    name = normalize_hostname(hostname)
    if not isinstance(as_of, datetime) or as_of.tzinfo is None or as_of.utcoffset() is None or as_of.microsecond:
        raise AuditError("as-of must include a timezone and whole seconds")
    as_of = as_of.astimezone(UTC)
    if isinstance(warn_days, bool) or not isinstance(warn_days, int) or not 0 <= warn_days <= 3650:
        raise AuditError("warn-days must be an integer from 0 to 3650")
    binary = binary or require_openssl()
    leaf_blocks = read_public_bundle(Path(cert), "leaf", exactly_one=True)
    trust_blocks = read_public_bundle(Path(ca), "trust")
    chain_blocks = read_public_bundle(Path(chain), "chain") if chain is not None else []

    not_before, not_after = x509_dates(binary, leaf_blocks[0])
    validate_bundle(binary, trust_blocks, "trust")
    validate_bundle(binary, chain_blocks, "chain")
    state = validity_status(not_before, not_after, as_of, warn_days)

    # Verify the exact public PEM bytes that were validated, using temporary
    # names rather than the caller's paths. No private key ever enters this lab.
    try:
        with tempfile.TemporaryDirectory(prefix="tls-cert-audit-") as directory:
            base = Path(directory)
            leaf_file, trust_file = base / "leaf.pem", base / "trust.pem"
            leaf_file.write_bytes(leaf_blocks[0])
            trust_file.write_bytes(b"".join(trust_blocks))
            flags = [
                "-CAfile", str(trust_file), "-no-CApath", "-no-CAstore",
                "-purpose", "sslserver", "-attime", str(int(as_of.timestamp())),
            ]
            if chain_blocks:
                chain_file = base / "chain.pem"
                chain_file.write_bytes(b"".join(chain_blocks))
                flags += ["-untrusted", str(chain_file)]
            chain_result = verify(binary, flags, leaf_file)
            hostname_result = (
                verify(binary, [*flags, "-verify_hostname", name], leaf_file)
                if chain_result["status"] == "pass"
                else {"status": "not_checked", "errors": []}
            )
    except (OSError, OverflowError) as exc:
        raise AuditError("unable to stage public certificates for offline verification") from exc

    findings = []
    if state != "valid":
        findings.append({"renewal_due": "leaf_renewal_due", "expired": "leaf_expired", "not_yet_valid": "leaf_not_yet_valid"}[state])
    if chain_result["status"] != "pass":
        findings.append("chain_or_server_purpose_failed")
    if hostname_result["status"] == "fail":
        findings.append("hostname_verification_failed")
    return {
        "as_of": iso_time(as_of),
        "expected_dns_name": name,
        "leaf_validity": {
            "not_before": iso_time(not_before),
            "not_after": iso_time(not_after),
            "seconds_remaining": int((not_after - as_of).total_seconds()),
            "renewal_warning_days": warn_days,
            "status": state,
        },
        "chain_and_server_purpose": chain_result,
        "hostname_verification": hostname_result,
        "findings": findings,
        "result": "review" if findings else "pass",
    }


def demo(binary: str | None = None) -> dict[str, Any]:
    """Run a deterministic matrix on bundled public certificates and fixed times."""
    binary = binary or require_openssl()
    fixtures = Path(__file__).resolve().parents[1] / "fixtures" / "tls_certificates"
    server, root, issuing = (fixtures / f for f in ("server.pem", "root.pem", "issuing.pem"))
    baseline = "2026-12-11T00:00:00Z"
    cases = [
        # case, cert, chain, DNS, as-of, expected validity/chain/hostname and error code (if any)
        ("healthy", server, issuing, "web.lab.test", baseline, ("valid", "pass", "pass"), None),
        ("missing_intermediate", server, None, "web.lab.test", baseline, ("valid", "fail", "not_checked"), 20),
        ("hostname_mismatch", server, issuing, "other.lab.test", baseline, ("valid", "pass", "fail"), 62),
        ("renewal_window", server, issuing, "web.lab.test", "2027-01-02T00:00:00Z", ("renewal_due", "pass", "pass"), None),
        ("expired", server, issuing, "web.lab.test", "2027-02-01T00:00:00Z", ("expired", "fail", "not_checked"), 10),
        ("not_yet_valid", server, issuing, "web.lab.test", "2026-11-30T00:00:00Z", ("not_yet_valid", "fail", "not_checked"), 9),
        ("wrong_certificate_purpose", fixtures / "client-only.pem", issuing, "web.lab.test", baseline, ("valid", "fail", "not_checked"), 26),
    ]
    results = []
    for case, cert, chain, host, at, expected, code in cases:
        report = audit_certificate(cert, root, chain, host, parse_as_of(at), binary=binary)
        actual = (
            report["leaf_validity"]["status"],
            report["chain_and_server_purpose"]["status"],
            report["hostname_verification"]["status"],
        )
        error_codes = [e["code"] for section in ("chain_and_server_purpose", "hostname_verification") for e in report[section]["errors"]]
        expected_result = "pass" if expected == ("valid", "pass", "pass") else "review"
        matched = (
            actual == expected and report["result"] == expected_result
            and (not error_codes if code is None else code in error_codes)
        )
        results.append({
            "case": case,
            "expected": {
                "leaf_validity": expected[0],
                "chain_and_server_purpose": expected[1],
                "hostname_verification": expected[2],
                "result": expected_result,
                "openssl_error_code": code,
            },
            "matched": matched,
            "report": report,
        })
    return {
        "fixture": "fictional public certificates; no network connections",
        "cases": results, "all_expected": all(item["matched"] for item in results),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="verify an explicit leaf, trust bundle and optional intermediate bundle")
    check.add_argument("--cert", type=Path, required=True, help="one public leaf PEM file")
    check.add_argument("--ca", type=Path, required=True, help="explicit trusted public CA PEM bundle")
    check.add_argument("--chain", type=Path, help="untrusted public intermediate PEM bundle")
    check.add_argument("--hostname", required=True, help="expected DNS name, not a URL")
    check.add_argument("--as-of", help="whole-second ISO 8601 timestamp with timezone; defaults to UTC now")
    check.add_argument("--warn-days", type=int, default=30, help="leaf renewal review window, default 30")
    sub.add_parser("demo", help="reproduce seven fixed fictional-certificate scenarios")
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            report = demo()
            exit_code = 0 if report["all_expected"] else 1
        else:
            at = parse_as_of(args.as_of) if args.as_of else datetime.now(UTC).replace(microsecond=0)
            report = audit_certificate(args.cert, args.ca, args.chain, args.hostname, at, args.warn_days)
            exit_code = 0 if report["result"] == "pass" else 1
    except AuditError as exc:
        print(f"input/tool error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

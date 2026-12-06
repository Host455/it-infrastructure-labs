#!/usr/bin/env python3
"""Review a normalized, sanitized AD learning snapshot without accessing AD."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
from typing import Iterable

FIELDS = (
    "account_id", "account_kind", "enabled", "created_utc",
    "last_logon_utc", "password_never_expires", "expires_utc",
)
ACCOUNT_KINDS = {"human", "service", "unknown"}
ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


def parse_timestamp(value: str) -> datetime:
    """Require an explicitly timezone-aware ISO-8601 time."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        timestamp = datetime.fromisoformat(text)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError
        return timestamp.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Use an ISO-8601 timestamp with an explicit UTC offset.") from exc


def parse_optional_timestamp(value: str) -> datetime | None:
    return parse_timestamp(value) if value.strip() else None


def parse_bool(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise ValueError("Boolean fields must be true or false.")
    return normalized == "true"


@dataclass(frozen=True)
class Account:
    account_id: str
    account_kind: str
    enabled: bool
    created_utc: datetime
    last_logon_utc: datetime | None
    password_never_expires: bool
    expires_utc: datetime | None

    @classmethod
    def from_row(cls, row: dict) -> "Account":
        if set(row) != set(FIELDS) or any(not isinstance(v, str) for v in row.values()):
            raise ValueError("Row does not match the normalized schema.")
        alias = row["account_id"].strip()
        if not ALIAS.fullmatch(alias):
            raise ValueError("Use a short sanitized account alias (letters, digits, underscore or hyphen).")
        kind = row["account_kind"].strip().lower()
        if kind not in ACCOUNT_KINDS:
            raise ValueError("Account kind must be human, service or unknown.")
        return cls(
            alias, kind, parse_bool(row["enabled"]), parse_timestamp(row["created_utc"]),
            parse_optional_timestamp(row["last_logon_utc"]),
            parse_bool(row["password_never_expires"]), parse_optional_timestamp(row["expires_utc"]),
        )


def read_accounts(handle) -> list[Account]:
    reader = csv.DictReader(handle, strict=True)
    if reader.fieldnames is None or tuple(reader.fieldnames) != FIELDS:
        raise ValueError("CSV header must match the documented field names and order.")
    accounts = []
    seen = set()
    for row in reader:
        try:
            account = Account.from_row(row)
            key = account.account_id.casefold()
            if key in seen:
                raise ValueError("Duplicate account alias; aliases are case-insensitive.")
            seen.add(key)
            accounts.append(account)
        except ValueError as exc:
            raise ValueError(f"Invalid account record at CSV line {reader.line_num}: {exc}") from exc
    return accounts


def iso_utc(timestamp: datetime) -> str:
    return timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def audit_accounts(accounts: Iterable[Account], as_of: datetime,
                   stale_days: int = 90, expiry_window_days: int = 14) -> dict:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("Audit time must include a timezone.")
    if type(stale_days) is not int or not 1 <= stale_days <= 3650:
        raise ValueError("Stale-days must be between 1 and 3650.")
    if type(expiry_window_days) is not int or not 0 <= expiry_window_days <= 365:
        raise ValueError("Expiry-window-days must be between 0 and 365.")
    as_of = as_of.astimezone(timezone.utc)
    rows = sorted(accounts, key=lambda a: a.account_id.casefold())
    if len({a.account_id.casefold() for a in rows}) != len(rows):
        raise ValueError("Duplicate account alias.")
    findings = []
    stale_delta = timedelta(days=stale_days)
    expiry_delta = timedelta(days=expiry_window_days)

    def add(account: Account, rule: str, category: str, detail: str, **evidence):
        findings.append({
            "account_id": account.account_id,
            "account_kind": account.account_kind,
            "rule": rule,
            "category": category,
            **evidence,
            "review_note": detail,
        })

    for account in rows:
        if account.created_utc > as_of:
            raise ValueError("An account creation timestamp is after the audit time; use a consistent snapshot.")
        last = account.last_logon_utc
        activity_valid = True
        if last is not None and last > as_of:
            add(account, "future_logon_timestamp", "data_quality",
                "Review time synchronization and the source snapshot; do not classify this timestamp as stale.",
                last_logon_utc=iso_utc(last))
            activity_valid = False
        elif last is not None and last < account.created_utc:
            add(account, "logon_before_creation", "data_quality",
                "Review the export mapping, account history and timestamp consistency.",
                last_logon_utc=iso_utc(last))
            activity_valid = False

        # Disabled accounts are counted; do not report enabled-account policy rules for them.
        if not account.enabled:
            continue
        if account.expires_utc is not None:
            remaining = account.expires_utc - as_of
            if remaining <= timedelta(0):
                add(account, "enabled_but_expired", "lifecycle",
                    "Reconcile account lifecycle and owner record. Enabled is not proof of current sign-in eligibility.",
                    expires_utc=iso_utc(account.expires_utc))
            elif remaining <= expiry_delta:
                add(account, "expiry_due_soon", "lifecycle",
                    "Confirm the expiration requirement and owner-approved next step.",
                    expires_utc=iso_utc(account.expires_utc), whole_days_until_expiry=remaining.days)

        if account.password_never_expires:
            add(account, "password_expiry_exception", "policy",
                "Check the approved password/service-account policy and documented exception; do not rotate automatically.")

        if last is None and as_of - account.created_utc >= stale_delta:
            add(account, "missing_logon_evidence", "activity",
                "No logon timestamp was supplied for an older enabled account. Missing is not proof of never-used.",
                whole_days_since_creation=(as_of - account.created_utc).days)
        elif last is not None and activity_valid and as_of - last >= stale_delta:
            add(account, "stale_activity_review", "activity",
                "Review approximate activity evidence and confirm operational need with the account owner before any change.",
                last_logon_utc=iso_utc(last), whole_days_since_logon=(as_of - last).days)

    enabled = sum(a.enabled for a in rows)
    return {
        "status": "needs_review" if findings else "no_findings" if rows else "no_data",
        "as_of_utc": iso_utc(as_of),
        "thresholds_days": {"stale": stale_days, "expiry_window": expiry_window_days},
        "summary": {
            "accounts": len(rows),
            "enabled": enabled,
            "disabled": len(rows) - enabled,
            "accounts_with_findings": len({f["account_id"] for f in findings}),
            "findings": len(findings),
            "findings_by_rule": dict(sorted(Counter(f["rule"] for f in findings).items())),
        },
        "findings": findings,
        "scope_note": "Review candidates only; normalized timestamps and account metadata are not proof of compromise or effective access.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file", type=Path, help="Normalized CSV with sanitized account aliases")
    parser.add_argument("--as-of", required=True, help="Explicit timezone-aware ISO-8601 audit time")
    parser.add_argument("--stale-days", type=int, default=90)
    parser.add_argument("--expiry-window-days", type=int, default=14)
    args = parser.parse_args(argv)
    try:
        as_of = parse_timestamp(args.as_of)
        with args.csv_file.open(encoding="utf-8-sig", newline="") as handle:
            accounts = read_accounts(handle)
        report = audit_accounts(accounts, as_of, args.stale_days, args.expiry_window_days)
    except (OSError, UnicodeError, csv.Error, ValueError, OverflowError):
        # Don't echo source paths, raw rows, account names or actual directory details to stderr.
        print("Invalid/unreadable input or audit parameters. Check the documented CSV schema and dates.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return {"no_findings": 0, "needs_review": 1, "no_data": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())

"""Review a normalized, fictional IPv4 DHCP scope snapshot (offline)."""

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path


@dataclass(frozen=True)
class Scope:
    network: IPv4Network
    start: IPv4Address
    end: IPv4Address
    gateway: IPv4Address
    excluded: set[IPv4Address]
    reservations: dict[IPv4Address, str]

    def is_host(self, address: IPv4Address) -> bool:
        return self.network.network_address < address < self.network.broadcast_address

    def in_pool(self, address: IPv4Address) -> bool:
        return self.start <= address <= self.end


def require_fields(value: object, fields: set[str], label: str) -> dict:
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError(f"{label} requires exactly these fields: {', '.join(sorted(fields))}")
    return value


def parse_address(value: object, label: str) -> IPv4Address:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an IPv4 address string")
    try:
        return IPv4Address(value)
    except ValueError:
        raise ValueError(f"{label} must be an IPv4 address string") from None


def utc_time(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a timezone-aware ISO timestamp")
    try:
        timestamp = value[:-1] + "+00:00" if value.endswith("Z") else value
        parsed = datetime.fromisoformat(timestamp)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError(f"{label} must be a timezone-aware ISO timestamp") from None


def client_alias(value: object, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"lab-[a-z0-9][a-z0-9-]{0,31}", value):
        raise ValueError(f"{label} must use a lowercase fictional lab-* alias")
    return value


def parse_scope(value: object) -> Scope:
    data = require_fields(
        value,
        {"network", "pool_start", "pool_end", "gateway", "excluded_addresses", "reservations"},
        "scope",
    )
    try:
        if not isinstance(data["network"], str) or "/" not in data["network"]:
            raise ValueError
        network = IPv4Network(data["network"], strict=True)
        if network.prefixlen > 30:
            raise ValueError
    except ValueError:
        raise ValueError("scope.network must be a canonical IPv4 subnet with prefix /0 through /30") from None

    if not isinstance(data["excluded_addresses"], list) or not isinstance(data["reservations"], dict):
        raise ValueError("scope exclusions must be a list and reservations an address-to-alias object")
    excluded = {
        parse_address(address, "excluded address") for address in data["excluded_addresses"]
    }
    if len(excluded) != len(data["excluded_addresses"]):
        raise ValueError("scope contains duplicate excluded addresses")
    reservations = {
        parse_address(address, "reservation address"): client_alias(alias, "reservation client")
        for address, alias in data["reservations"].items()
    }
    scope = Scope(
        network,
        parse_address(data["pool_start"], "pool_start"),
        parse_address(data["pool_end"], "pool_end"),
        parse_address(data["gateway"], "gateway"),
        excluded,
        reservations,
    )
    if scope.start > scope.end:
        raise ValueError("pool_start must be at or before pool_end")
    if not all(scope.is_host(address) for address in (scope.start, scope.end, scope.gateway)):
        raise ValueError("pool boundaries and gateway must be usable hosts in scope.network")
    if not all(scope.in_pool(address) for address in excluded):
        raise ValueError("excluded addresses must be inside the configured pool")
    if not all(scope.is_host(address) for address in reservations):
        raise ValueError("reservation addresses must be usable hosts in the subnet")
    if excluded.intersection(reservations):
        raise ValueError("exclusions and reservations must be disjoint in this snapshot model")
    return scope


def read_active_claims(records: object, as_of: datetime) -> tuple[dict[IPv4Address, set[str]], int]:
    """Group unexpired claims by IP and count expired records separately."""
    if not isinstance(records, list):
        raise ValueError("leases must be a list")
    active: dict[IPv4Address, set[str]] = defaultdict(set)
    expired = 0
    for index, value in enumerate(records, start=1):
        label = f"lease {index}"
        row = require_fields(value, {"client", "address", "expires"}, label)
        alias = client_alias(row["client"], f"{label} client")
        address = parse_address(row["address"], f"{label} address")
        expires = utc_time(row["expires"], f"{label} expiry")
        if expires > as_of:
            active[address].add(alias)
        else:
            expired += 1
    return active, expired


def audit_snapshot(value: object, warn_percent: int = 80) -> dict:
    if type(warn_percent) is not int or not 1 <= warn_percent <= 100:
        raise ValueError("warn_percent must be an integer from 1 through 100")
    data = require_fields(value, {"as_of", "scope", "leases"}, "snapshot")
    as_of = utc_time(data["as_of"], "as_of")
    scope = parse_scope(data["scope"])
    active, expired = read_active_claims(data["leases"], as_of)

    # Count addresses, including both endpoints, without enumerating a subnet.
    pool_size = int(scope.end) - int(scope.start) + 1
    reserved_in_pool = sum(scope.in_pool(address) for address in scope.reservations)
    capacity = pool_size - len(scope.excluded) - reserved_in_pool
    occupied = sum(
        scope.in_pool(address) and address not in scope.excluded and address not in scope.reservations
        for address in active
    )
    findings = []

    if scope.gateway in scope.reservations:
        findings.append({
            "code": "gateway_reserved",
            "address": str(scope.gateway),
            "detail": "The configured gateway is reserved for a DHCP client.",
        })
    elif scope.in_pool(scope.gateway) and scope.gateway not in scope.excluded:
        findings.append({
            "code": "gateway_in_dynamic_pool",
            "address": str(scope.gateway),
            "detail": "The configured dynamic pool can issue the gateway address.",
        })

    for address, clients in sorted(active.items()):
        context = {"address": str(address), "clients": sorted(clients)}
        if len(clients) > 1:
            findings.append({
                "code": "conflicting_active_claims", **context,
                "detail": "Distinct client aliases claim this unexpired address.",
            })
        if not scope.is_host(address):
            findings.append({
                "code": "lease_outside_usable_subnet", **context,
                "detail": "The claimed address is outside the usable host range.",
            })
        elif address == scope.gateway:
            findings.append({
                "code": "lease_on_gateway", **context,
                "detail": "A client claims the configured gateway address.",
            })
        elif address in scope.excluded:
            findings.append({
                "code": "lease_on_excluded_address", **context,
                "detail": "A client claims an address excluded from this pool.",
            })
        elif address in scope.reservations:
            expected = scope.reservations[address]
            if clients - {expected}:
                findings.append({
                    "code": "reservation_mismatch", **context,
                    "expected_client": expected,
                    "detail": "A claimant differs from the configured reservation client.",
                })
        elif not scope.in_pool(address):
            findings.append({
                "code": "lease_outside_pool", **context,
                "detail": "An unexpired claim is outside the pool and reserved addresses.",
            })

    if capacity == 0:
        findings.append({"code": "no_dynamic_capacity", "detail": "No general dynamic slots remain configured."})
    elif occupied == capacity:
        findings.append({"code": "pool_fully_claimed", "detail": "Every configured dynamic slot is claimed in the snapshot."})
    elif 100 * occupied >= warn_percent * capacity:
        findings.append({"code": "pool_utilization_high", "detail": "Claimed dynamic slots meet or exceed the review threshold."})

    return {
        "status": "needs_review" if findings else "no_findings",
        "as_of": as_of.isoformat().replace("+00:00", "Z"),
        "network": str(scope.network),
        "pool_start": str(scope.start),
        "pool_end": str(scope.end),
        "warn_percent": warn_percent,
        "pool_addresses": pool_size,
        "excluded_slots": len(scope.excluded),
        "reserved_slots_in_pool": reserved_in_pool,
        "dynamic_capacity": capacity,
        "lease_records": len(data["leases"]),
        "unexpired_records": len(data["leases"]) - expired,
        "expired_records": expired,
        "distinct_unexpired_addresses": len(active),
        "claimed_dynamic_slots": occupied,
        "unclaimed_dynamic_slots": capacity - occupied,
        "dynamic_utilization_percent": round(100 * occupied / capacity, 2) if capacity else None,
        "findings": findings,
    }


def reject_duplicate_keys(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="normalized synthetic JSON snapshot")
    parser.add_argument("--warn-percent", type=int, default=80, help="inclusive utilization review threshold (default: 80)")
    args = parser.parse_args()
    try:
        data = json.loads(args.snapshot.read_text(encoding="utf-8"), object_pairs_hook=reject_duplicate_keys)
        report = audit_snapshot(data, args.warn_percent)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

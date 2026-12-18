"""Replay negative DNS caching during an AD locator repair, entirely offline."""

import argparse
import csv
from pathlib import Path
from typing import NamedTuple

LOCATOR = "_ldap._tcp.dc._msdcs.ad.example.test."
DC = "dc01.ad.example.test."
FIXTURE = Path(__file__).with_name("queries.csv")


class Query(NamedTuple):
    second: int
    resolver: str
    owner: str
    rrtype: str


class Observation(NamedTuple):
    query: Query
    zone: str
    seen: str
    source: str
    remaining: int


def seconds(value: str) -> int:
    if not (value.isascii() and value.isdecimal() and int(value) < 2**31):
        raise ValueError("use whole seconds between 0 and 2147483647")
    return int(value)


def read_queries(path: Path) -> list[Query]:
    queries = []
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        if next(rows, []) != list(Query._fields):
            raise ValueError("expected header second,resolver,owner,rrtype")
        for line, row in enumerate(rows, 2):
            if len(row) != 4:
                raise ValueError(f"row {line} needs four fields")
            when, resolver, owner, rrtype = row
            if resolver not in {"branch", "control"} or owner not in {"dc", "locator"}:
                raise ValueError(f"row {line} needs a lab resolver and owner")
            if rrtype not in {"A", "AAAA", "SRV"}:
                raise ValueError(f"row {line} needs A, AAAA or SRV")
            query = Query(seconds(when), resolver, owner, rrtype)
            if queries and query.second < queries[-1].second:
                raise ValueError(f"row {line} goes back in time")
            queries.append(query)
    if not queries:
        raise ValueError("include at least one query")
    return queries


def zone_answer(q: Query, publish_at: int) -> str:
    """The DC has only A. The locator owner appears with its SRV record."""
    if q.owner == "locator" and q.second < publish_at:
        return "NXDOMAIN"
    available = {"dc": "A", "locator": "SRV"}
    return "ANSWER" if q.rrtype == available[q.owner] else "NODATA"


def replay(queries: list[Query], publish_at: int, soa_ttl: int,
           soa_minimum: int) -> list[Observation]:
    ttl = min(soa_ttl, soa_minimum)
    expires = {}
    observations = []
    for q in queries:
        # Ground truth for comparison only. A hit never refreshes its expiry.
        zone = zone_answer(q, publish_at)
        name_key = (q.resolver, q.owner, "*")
        type_key = (q.resolver, q.owner, q.rrtype)
        for key, result in ((name_key, "NXDOMAIN"), (type_key, "NODATA")):
            left = expires.get(key, 0) - q.second
            if left > 0:
                observations.append(Observation(q, zone, result, "cache", left))
                break
        else:
            left = 0
            if zone != "ANSWER":
                key = name_key if zone == "NXDOMAIN" else type_key
                left = ttl
                expires[key] = q.second + ttl
            observations.append(Observation(q, zone, zone, "zone", left))
    return observations


def report(queries: list[Query], publish_at: int, soa_ttl: int,
           soa_minimum: int) -> str:
    rows = replay(queries, publish_at, soa_ttl, soa_minimum)
    lines = [
        "# AD discovery with simulated DNS replies",
        "",
        f"- `dc` is `{DC}` with A `192.0.2.10` only.",
        f"- `locator` is `{LOCATOR}` with SRV `0 100 389 {DC}` from t={publish_at}s.",
        f"- Negative TTL = min({soa_ttl}, {soa_minimum}) = {min(soa_ttl, soa_minimum)}s.",
        "",
        "| t (s) | Resolver | Query | Zone now | Seen | Source | Negative TTL left (s) |",
        "|---:|---|---|---|---|---|---:|",
    ]
    for row in rows:
        q = row.query
        lines.append(f"| {q.second} | {q.resolver} | {q.owner} {q.rrtype} | "
                     f"{row.zone} | {row.seen} | {row.source} | {row.remaining} |")
    differences = sum(r.zone != r.seen for r in rows)
    lines.extend(["", f"**{differences} of {len(rows)}** replies differed from the zone at query time.", ""])
    # Report only actual observations, even when a recheck was possible earlier.
    last = {}
    for row in rows:
        if row.query.owner == "locator" and row.query.rrtype == "SRV":
            last[row.query.resolver] = row
    for resolver, row in last.items():
        when = row.query.second
        status = f"- Last SRV check via **{resolver}** at t={when}s returned {row.seen}."
        if row.remaining:
            status += f" The negative entry expires at t={when + row.remaining}s."
        lines.append(status)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=FIXTURE, help="synthetic timeline CSV")
    parser.add_argument("--publish-at", type=seconds, default=30, help="SRV publication second")
    parser.add_argument("--soa-ttl", type=seconds, default=300, help="SOA record TTL in seconds")
    parser.add_argument("--soa-minimum", type=seconds, default=120, help="SOA MINIMUM in seconds")
    args = parser.parse_args()
    try:
        queries = read_queries(args.queries)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    print(report(queries, args.publish_at, args.soa_ttl, args.soa_minimum))


if __name__ == "__main__":
    main()

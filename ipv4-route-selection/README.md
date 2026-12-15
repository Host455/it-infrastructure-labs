# IPv4 route selection and failover lab

A read-only Python drill for network support, NOC and system administration. Given a fictional route table, it explains which route matches each destination and how that choice changes when an interface is unavailable. The lab uses documentation address ranges and performs all lookups offline.

## How the lookup works

1. Compare the destination IP with every route prefix. Remove routes whose interfaces are marked down for this scenario.
2. Prefer the longest matching prefix. For equal prefixes in this model, prefer the lower metric.
3. Report a single selected route, an equal-cost tie, or no eligible route. The JSON explains the disposition of every matching route.

The implementation uses Python's `ipaddress` library for strict CIDR validation and membership checks. It sorts matches by descending prefix length and then ascending metric. A `null` gateway represents an on-link route. [RFC 1812, section 5.2.4.3](https://www.rfc-editor.org/rfc/rfc1812.html#section-5.2.4.3) · [Linux ip-route manual](https://www.man7.org/linux/man-pages/man8/ip-route.8.html)

## Quick start

From this folder with Python 3.10 or later:

```bash
python3 route_lookup.py sample_routes.json
python3 route_lookup.py sample_routes.json --down edge-a
python3 -m unittest -v
```

| Exit | Meaning |
|---:|---|
| 0 | Each destination has a single selected route |
| 1 | One or more destinations have no route or an equal-cost tie |
| 2 | Invalid arguments or snapshot |

[example_failover.json](example_failover.json) contains the generated output for `--down edge-a`. The command exits 1 because one destination loses its only matching path.

## 20-minute authorized lab

1. **Baseline, 5 min.** Run the first command and inspect the match for `198.51.100.200`. It chooses the primary `/25` at metric 100. The broader `/24` has metric 10 and receives the `less_specific` explanation. The second destination uses the `/24`, and the third uses the default.
2. **Failure, 5 min.** Run the second command followed by `echo "$?"`. The first destination moves to `edge-b` on the same `/25` with metric 200. The second stays on `edge-b`. The third shows `no_route` because the default points through `edge-a`. Expect exit 1.
3. **Restore a backup default, 10 min.** Work on a temporary copy and add a default via the backup gateway.

```bash
snapshot=$(mktemp)
python3 - "$snapshot" <<'PY'
import json
from pathlib import Path
import sys

data = json.loads(Path("sample_routes.json").read_text(encoding="utf-8"))
data["routes"].append({
    "prefix": "0.0.0.0/0", "via": "203.0.113.1", "interface": "edge-b", "metric": 50
})
Path(sys.argv[1]).write_text(json.dumps(data), encoding="utf-8")
PY
python3 route_lookup.py "$snapshot" --down edge-a
echo "$?"
rm -- "$snapshot"
```

Success means the third destination now uses the backup default, the first still uses the backup `/25`, and the program exits 0. Write a two-sentence handoff that states the impact and cites the routes that changed.

**Interview question.** Why does a `/25` with metric 100 win over a `/24` with metric 10? **Answer.** Both prefixes match, so the more specific `/25` wins. The metric compares otherwise eligible routes for the same prefix.

**Your evidence.** Repeat the exercise with the standby default metric set to 60. Record the prefix, egress interface and outcome for each destination before the simulated outage, during it and after the lab recovery. Use the fictional inputs in a short write-up.

## Scope and validation

The simulator models one IPv4 routing table with manually specified link state. It omits routing protocol convergence, policy routing, next-hop reachability, packet transmission, ACLs and ECMP hashing. On a real device, a routing-table result is one piece of evidence for connectivity troubleshooting.

The code and sample report were prepared with AI assistance. The 13 automated tests and the backup-default recovery exercise ran in a separate Linux validation environment on 15 December 2026. The exercise above is available for Jils Roy to perform independently.

[Back to portfolio](../README.md)

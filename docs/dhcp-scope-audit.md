# DHCP scope and lease health check

[Back to portfolio](../README.md) · [Network troubleshooting runbook](network-support.md)

## What this lab demonstrates

A DHCP server lends an IPv4 address to a client for a period of time (the lease). A scope defines the subnet and address range available for assignment. Exclusions keep specific addresses out of the allocation range, while reservations dedicate specific addresses to identified DHCP clients. These concepts help an IT support engineer investigate IP conflicts and clients that cannot obtain an address.

A typical initial DHCPv4 address allocation uses Discover, Offer, Request and Acknowledge (DORA). An exhausted pool may prevent a new allocation. If a real client receives no offer, also check DHCP server availability, the VLAN and relay path, and client policy.

This read-only Python utility reviews a single normalized IPv4 scope snapshot. It calculates the configured general-client pool capacity, checks the lease records for inconsistent claims and reports capacity pressure. It works offline, requires only Python 3.10+ and sends no network traffic.

## The fictional network

| Item | Value |
| --- | --- |
| Subnet | `192.0.2.0/28` (usable host addresses `.1`–`.14`) |
| Gateway | `192.0.2.1` |
| Inclusive scope pool | `.2`–`.11`, ten addresses |
| Exclusion | `.4`, held back from the pool |
| Reservation | `.5`, assigned to `lab-printer` |
| General-client capacity | 10 − 1 excluded − 1 reserved = 8 |

At 10:00 UTC, seven distinct general-client addresses have unexpired lease claims. Two fictional clients claim `.8`, and the old `.11` record expires exactly at the snapshot time. The script counts a disputed address once when calculating occupancy and separately raises a conflict finding. The examples use RFC 5737 documentation addresses and fictional client aliases.

## Files and code walkthrough

| File | Purpose |
| --- | --- |
| [script](../scripts/dhcp_scope_audit.py) | Validates scope configuration and timestamps, groups claims by IPv4 address, calculates utilization and emits JSON findings |
| [synthetic input](../fixtures/dhcp_scope_synthetic.json) | 13 entirely fictional lease records, including one expired record |
| [generated report](../fixtures/dhcp_scope_report.json) | Actual output from the supplied snapshot |
| [automated tests](../tests/test_dhcp_scope_audit.py) | Capacity, duplicate records, time boundaries, reservations, gateway, invalid input and CLI behavior |

`parse_scope()` uses Python's `ipaddress` module to validate the network, usable hosts and pool boundaries. `read_active_claims()` groups unexpired records into sets of client aliases per address. `audit_snapshot()` counts eligible addresses using integer range arithmetic and generates the findings. The capacity calculation never enumerates every address in a subnet.

## Normalized input contract

- `as_of` is the timestamp when the snapshot was observed, expressed with a timezone offset or `Z` (UTC).
- `scope.network` is a canonical IPv4 subnet with a prefix length from 0 through 30. The broadcast-network model excludes both network and broadcast addresses. `pool_start`, `pool_end` and `gateway` must be usable IPv4 hosts within the subnet. The pool includes both endpoints.
- `scope.excluded_addresses` is a list of unique individual addresses inside the pool. `scope.reservations` maps individual usable addresses to fictional client aliases. A reservation outside the pool is permitted by this **educational model** and consumes no general pool slot. Exclusion and reservation sets must be disjoint. Real servers have their own configuration and reservation semantics.
- `leases` is an array of issued lease records (current claims and historical expired claims only). Each row contains `client`, `address` and timezone-aware `expires`. A record is unexpired when `expires > as_of`. Equality counts as expired. Normalize the source and filter released, declined, tentative and other non-claim states before using this schema.
- A client alias uses `lab-` followed by lowercase letters, digits and hyphens. Assign aliases consistently per fictional client interface. Duplicate entries for the same client and address may remain in the row count but consume only one IP slot. Empty `leases` is valid when the supplied snapshot has no records.

The parser rejects malformed or unexpected fields, duplicate JSON keys, invalid addresses, ambiguous scope configuration and timezone-naive values. Alias format validation cannot establish that supplied data is anonymized. Use fictional data in public examples.

## Findings and interpretation

| Finding | Meaning |
| --- | --- |
| `conflicting_active_claims` | Multiple distinct aliases have unexpired claims for the same IP. Reconcile snapshot sources and lease ownership. |
| `lease_outside_usable_subnet` | An unexpired address is outside the subnet's usable host range, including network or broadcast addresses. |
| `lease_outside_pool` | An unexpired address is within the subnet but outside the pool and its known reservations. |
| `lease_on_excluded_address` | An unexpired client claim overlaps an excluded address. |
| `reservation_mismatch` | A claimant differs from the client associated with a reservation. |
| `gateway_in_dynamic_pool`, `gateway_reserved`, `lease_on_gateway` | The gateway is eligible for ordinary allocation, is reserved for a client, or is claimed by a client. Review configuration. |
| `pool_utilization_high`, `pool_fully_claimed`, `no_dynamic_capacity` | The model reaches the inclusive warning threshold, has no unclaimed general-client slot, or configures zero general-client capacity. |

Pool capacity is the inclusive range minus the exclusions and the reservations inside that range. Claimed slots are distinct unexpired addresses eligible for general-client allocation under the supplied configuration. The `unclaimed_dynamic_slots` metric describes the snapshot. An incorrect gateway configuration may still show a slot as allocatable until the configuration is corrected. Server availability, address usage by static devices, and live allocation policy require further checks.

## Hands-on exercise (20 minutes)

In your own local Kali/Linux VM or another authorized lab, run from the repository root. Use `python` in place of `python3` if that is your installed Python 3 command. This exercise needs no DHCP server or admin privileges.

### 1. Review and run the baseline (5 minutes)

```bash
python3 -m unittest discover -s tests -p test_dhcp_scope_audit.py -v
python3 scripts/dhcp_scope_audit.py fixtures/dhcp_scope_synthetic.json
```

Compare your result with the actual validation run in this table.

| Metric | Value |
| --- | ---: |
| Total lease records | 13 |
| Unexpired / expired records | 12 / 1 |
| General-client capacity | 8 |
| Claimed / unclaimed general-client slots | 7 / 1 |
| Utilization | 87.5% |
| Review findings | 5 |

The exit code is `1` because the fixture deliberately needs review. The duplicate claim for `192.0.2.8` consumes one IP slot. Review findings also include an excluded-address claim, two out-of-range claims, and the utilization warning.

### 2. Tune the threshold (5 minutes)

```bash
python3 scripts/dhcp_scope_audit.py fixtures/dhcp_scope_synthetic.json --warn-percent 90
```

Expect four findings. Utilization is still 87.5%, so the warning disappears while the four data/conflict findings remain. Address capacity stays at eight.

### 3. Simulate resolving the duplicate claim (10 minutes)

Create a copy in the existing ignored `artifacts/` directory. Move `lab-conflict` to the last unclaimed address, `.11`, in the fictional snapshot only.

```bash
mkdir -p artifacts
python3 - <<'PY'
import json
from pathlib import Path

snapshot = json.loads(Path("fixtures/dhcp_scope_synthetic.json").read_text(encoding="utf-8"))
claim = next(row for row in snapshot["leases"] if row["client"] == "lab-conflict")
claim["address"] = "192.0.2.11"
Path("artifacts/dhcp_after.json").write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
PY
python3 scripts/dhcp_scope_audit.py artifacts/dhcp_after.json
```

The exercise succeeds when `conflicting_active_claims` disappears, `pool_fully_claimed` appears, `claimed_dynamic_slots` becomes 8, and `unclaimed_dynamic_slots` becomes 0. The snapshot has 100% utilization and four findings. This is a simulation of one address reassignment, with other configuration problems still present. Before making any real change, validate lease ownership, server-side state and scope policy, and follow the approved change process.

If you want to compare the concepts with your own Linux guest, `ip -4 addr` and `ip -4 route show default` display its current prefix and default route. Keep the actual output local. This optional reference exercise inspects the client configuration only.

### Interview question

**A scope has ten addresses, one exclusion and one reservation. Seven distinct general-client addresses are claimed, including one IP claimed by two clients. How many general-client slots are unclaimed in this snapshot?**

One. The scope has eight general-client slots, and a disputed IP counts as one occupied slot. Investigate both claims and verify lease and ARP evidence. Moving one claimant to the final slot in this simulation exhausts that pool. A new client could then be unable to receive an address. Check the DHCP server, relay and VLAN path as well if troubleshooting an actual client.

### Add your own sanitized evidence

After completing the three exercises yourself, add a dated note under `docs/evidence/` with the observed 87.5% and 100% values, the change in finding codes and your explanation in your own words. Include only the fictional data and your test result. Remove local usernames and paths from any screenshot you independently capture.

## Validation, exit codes and limits

- On 7 December 2026, the new utility passed all 20 tests in a separate Python 3.12 validation environment. The 29 existing portfolio tests also passed (49 total). The checked-in JSON report was generated by executing the utility against the synthetic fixture, and the tests verify it is reproducible. The threshold and simulated reassignment cases were tested as well.
- Exit `0` means the supplied snapshot produced no recognized findings. Exit `1` means review is needed. Exit `2` means input, arguments or parsing failed. Inspect the data and its completeness before concluding that a real scope is healthy.
- This is a learning companion, with one IPv4 scope and individual exclusions/reservations. It does not implement DHCP, discover servers, query real clients, parse vendor exports, perform ARP conflict checks, model IPv6, failover, declined addresses, offered leases, relay options or multi-subnet policies. Counts are model estimates from supplied data. Verify server and client evidence before making allocation or security decisions.
- AI-assisted code, synthetic data and separate-environment validation are provided for Jils Roy's portfolio. The personal exercise above remains for Jils to complete and document independently. No live network or production deployment is claimed.

## References

- [RFC 2131 — Dynamic Host Configuration Protocol](https://www.rfc-editor.org/rfc/rfc2131)
- [Microsoft Learn — DHCP scopes in Windows Server](https://learn.microsoft.com/windows-server/networking/technologies/dhcp/dhcp-scopes)
- [RFC 5737 — IPv4 addresses reserved for documentation](https://www.rfc-editor.org/rfc/rfc5737.html)
- [Python documentation — ipaddress](https://docs.python.org/3/library/ipaddress.html)

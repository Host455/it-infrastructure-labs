# IT Infrastructure & Security Operations Labs

A practical, entry-level portfolio by Jils Roy: Windows Server and Active Directory, Linux administration, network troubleshooting, and SOC-oriented log analysis. It combines my recorded training and academic work with reproducible demonstrations and reference runbooks.

## Start here

| Case study | What it demonstrates | Evidence |
| --- | --- | --- |
| [Windows Server & Active Directory](docs/windows-ad-lab.md) | AD DS, user/group administration, GPO, DNS, domain join diagnostics | Training summary and reproducible validation checklist |
| [Active Directory DNS cache lab](ad-dns-cache/README.md) | Explain why domain controller discovery still fails after an SRV repair | [Two-resolver replay](ad-dns-cache/example.md), 14 tests and a 20-minute exercise |
| [AD account lifecycle review](docs/ad-account-audit.md) | Account hygiene, activity/expiry review, evidence validation, Python reporting | Synthetic normalized accounts, real generated JSON, 16 new tests |
| [Linux journal integrity investigation](docs/linux-journal-triage.md) | Linux log investigation, evidence preservation and operational triage | Sanitized observation from my 2 December 2026 lab; runnable report utility |
| [Network support runbook](docs/network-support.md) | TCP/IP, DNS, DHCP, VLAN fundamentals, connectivity troubleshooting | Reference workflow based on hands-on training |
| [IPv4 route selection and failover](ipv4-route-selection/README.md) | Longest-prefix match, metrics, standby next hops, and NOC handoffs | Offline route decisions and 13 automated tests |
| [DHCP scope and lease health check](docs/dhcp-scope-audit.md) | IPv4 scope capacity, address conflicts, lease expiry, exclusions and reservations | Synthetic snapshot, generated JSON report, 20 automated tests |
| [Switch port and VLAN drift audit](docs/switch-port-audit.md) | Access/trunk modes, administrative and link states, native and allowed VLANs, configuration drift | Fictional switch snapshot, generated JSON report, 25 automated tests |
| [HTTP liveness and readiness troubleshooting](docs/service-health-lab.md) | Loopback HTTP probing, status and exit-code interpretation, simulated dependency recovery, Docker healthcheck concepts | Live synthetic HTTP demo, generated JSON report, 21 automated tests |
| [Service desk incident triage & first-response SLA](docs/service-desk-triage.md) | Impact/urgency prioritization, timezone-aware response deadlines, ticket lifecycle and escalation reasoning | Fictional tickets, generated JSON report and 24 automated tests |
| [TLS certificate trust, identity & renewal triage](docs/tls-certificate-audit.md) | X.509 trust chain, SAN/hostname, certificate purpose, expiry and diagnostic exit codes | Four fictional public certificates, actual seven-case OpenSSL report and 31 automated tests |
| [SQLite backup and restore validation](docs/sqlite-restore-drill.md) | WAL-aware snapshots, isolated restores, structural integrity and recovery checkpoint checks | Actual three-scenario SQLite report and 18 automated tests |
| [SMB share and NTFS access review](docs/smb-access-review.md) | Effective read/write decisions, group membership, and least-privilege troubleshooting | Six fictional requests, generated JSON and 20 automated tests |
| [Splunk SIEM & HIDS case study](docs/soc-hids-lab.md) | SPL search, suspicious login triage, file integrity monitoring | Academic project summary; synthetic events and standalone demonstration |

## Try the defensive utilities

Python 3.10+; no third-party Python packages are required. The TLS certificate lab and its integration tests also require the OpenSSL 3.x or newer command-line tool.

```bash
git clone https://github.com/Host455/it-infrastructure-labs.git
cd it-infrastructure-labs
python -m unittest discover -s tests -v
python scripts/journal_verify_report.py fixtures/journal_verify_sample.txt --json
```

The journal fixture deliberately includes integrity failures; the report exits with code 1 to signal attention is needed. See the [Linux case study](docs/linux-journal-triage.md) for the interpretation and exit codes.

The [HIDS case study](docs/soc-hids-lab.md) includes a second local demo that creates a SHA-256 baseline and detects a changed file.

The [AD account lifecycle review](docs/ad-account-audit.md) is an offline, read-only companion utility:

```bash
python scripts/ad_account_audit.py fixtures/ad_accounts_synthetic.csv --as-of 2026-12-06T00:00:00Z
```

The synthetic report returns 8 review findings across 7 fictional accounts (exit 1). It does not connect to AD or change accounts.

The [DHCP scope and lease health check](docs/dhcp-scope-audit.md) reviews a fictional IPv4 scope offline:

```bash
python scripts/dhcp_scope_audit.py fixtures/dhcp_scope_synthetic.json
```

The sample has eight general-client slots, seven distinct occupied slots (87.5% utilization) and five review findings (exit 1). Follow the case study to simulate resolving a duplicate claim and see the resulting capacity pressure.

The [switch port and VLAN drift audit](docs/switch-port-audit.md) compares intended and observed Layer 2 settings offline:

```bash
python scripts/switch_port_audit.py fixtures/switch_ports_synthetic.json
```

The sample produces nine review findings (exit 1). The learning exercise simulates two configuration corrections, leaving five findings, then verifies a matching synthetic snapshot with zero findings (exit 0). No live devices are contacted or changed.

The [HTTP liveness and readiness lab](docs/service-health-lab.md) runs a real, disposable loopback HTTP service:

```bash
python3 scripts/service_health_lab.py demo
```

The generated report shows liveness HTTP 200 with readiness HTTP 503 before a simulated dependency becomes ready, followed by HTTP 200 for both without restarting the demo. `demo` exits 0 when the expected transition is reproduced. A 20-minute personal exercise and optional Docker healthcheck procedure are documented; the Docker procedure was not executed in the validation environment.

The [service desk incident triage lab](docs/service-desk-triage.md) evaluates fictional help-desk tickets with an illustrative continuous first-response policy:

```bash
python3 scripts/service_desk_triage.py fixtures/service_desk_tickets_synthetic.json
```

The fixture has four tickets awaiting their first response (sorted by priority and deadline), one responded but unresolved ticket and one resolved ticket with a historical late response. The sample exits 1 for review-worthy SLA states. The 20-minute exercise demonstrates that timely acknowledgement changes the response queue but does not establish resolution. No ServiceNow, Jira or live ticketing system is connected.

The [TLS certificate triage lab](docs/tls-certificate-audit.md) performs actual offline cryptographic path, server-purpose and DNS hostname verification using fictional public certificates:

```bash
python3 scripts/tls_cert_audit.py demo
```

All seven simulated cases reproduce the expected healthy, missing-intermediate, wrong-hostname, renewal-window, expired, not-yet-valid and client-only certificate outcomes. The demo exits 0 when all scenarios match; individual review findings return exit 1 when using the `check` command. No network requests, private keys or trust-store changes are involved. The guide includes a 20-minute personal exercise.

The [SQLite backup and restore drill](docs/sqlite-restore-drill.md) creates and restores a fictional transaction ledger in temporary local files:

```bash
python3 scripts/sqlite_restore_drill.py fixtures/sqlite_restore_scenarios.json
```

The backup API restores through transaction 3. A main-file-only copy passes the SQLite integrity check but restores only transaction 1. A truncated backup fails to restore. The mixed fixture exits 1 for the two review cases. The guide includes a 20-minute exercise with a healthy but outdated backup.

The [SMB share and NTFS access review](docs/smb-access-review.md) compares fictional read and write requests against intended access:

```bash
python3 scripts/smb_access_review.py fixtures/smb_access_synthetic.json
```

The six-request fixture exits 1 with two unexpected denials and one unexpected grant. The 20-minute exercise changes three fictional group memberships and confirms that all six decisions then meet policy.

## Validation

The original companion utilities passed 13 unit tests on 5 December 2026. On 6 December, all 29 tests passed (13 original plus 16 new AD-account review tests); the AD report was generated from synthetic input. The reduced journal fixture produced its expected counts, the file-integrity demo reported `ok` then `changed`, and the synthetic CSV's repeated-login count was independently checked. Windows, networking and Splunk instructions are reference runbooks; their full environments were not re-executed during this documentation pass.

On 7 December 2026, all **49 tests passed** (29 prior plus 20 new DHCP-review tests) in a separate Python 3.12 validation environment. The DHCP example is reproduced from a fictional scope snapshot, including the threshold and simulated duplicate-claim reassignment exercises.

On 8 December 2026, all **74 tests passed** (49 prior plus 25 new switch-port review tests) in a separate Python 3.12.16 environment. The switch-audit report is generated from a fictional baseline and observation; the partial-correction and fully matching examples verify the expected finding counts. Live switch administration and production troubleshooting were not executed.

On 9 December 2026, all **95 tests passed** (74 prior plus 21 new service-health tests) in a separate Python 3.12.16 Linux validation environment. The new demo report comes from actual loopback HTTP requests against a synthetic service, and a separate CLI smoke test confirmed the readiness change without restarting it. Docker was unavailable in that environment; the optional container exercise remains to be reproduced. No production deployment or independent completion by the portfolio owner is claimed.

On 10 December 2026, all **119 tests passed** (95 prior plus 24 new service-desk triage tests) in a separate Python 3.12.16 Linux validation environment. The new report was generated from six synthetic tickets using the documented training policy; the CLI and the simulated no-action versus timely-response scenarios were verified. This is an offline AI-assisted exercise, not production ITSM integration or independent completion by the portfolio owner.

On 11 December 2026, all **150 tests passed** (119 prior plus 31 new TLS-certificate tests) in a separate Linux validation environment with Python 3.12.16 and OpenSSL 3.5.10. The seven-case demonstration used real OpenSSL verification of fictional public certificates at fixed times and generated the committed JSON report. No private keys, real endpoints, production deployments or independent owner completion are claimed.

On 12 December 2026, all **168 tests passed** (150 prior plus 18 backup-and-restore tests) in a separate Linux validation environment with Python 3.12.16 and SQLite 3.53.1. The three-scenario JSON report was generated from actual SQLite operations on disposable synthetic databases as part of the AI-assisted validation.

On 13 December 2026, all **188 tests passed** (168 prior plus 20 SMB/NTFS review tests) in a separate Linux validation environment with Python 3.12.16. The generated report and membership exercise use fictional group grants and requests in a deliberately limited allow-only model.

## Evidence and scope

- Lab activities and the recorded journal verification observation are based on my training and personal learning records.
- Runbooks, synthetic fixtures and companion Python utilities were prepared with AI assistance to make the learning exercises reproducible. They are not represented as the original academic application or as independently executed production work.
- Validation commands in reference runbooks describe checks to reproduce; sample results are labeled. No fabricated screenshots, production metrics or security incidents are claimed.
- All examples are for systems I own or am authorized to administer. No credentials, raw host logs, actual infrastructure addresses, or private application data are included.

## Repository structure

```text
docs/       Case studies and troubleshooting runbooks
fixtures/   Small, synthetic data sets for safe local exercises
scripts/    Defensive Python learning utilities
tests/      Automated unit tests
```

**Career focus:** Junior System Administration, Linux Administration, IT Infrastructure & Support, NOC and SOC L1.

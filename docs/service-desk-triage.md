# Service desk incident triage and first-response SLA

[Back to portfolio](../README.md)

**Offline IT support learning lab · Python 3.10+ · Standard library only**

## Why this case study exists

An IT support technician can receive a site-wide network outage, one user's
password-reset request and a slow application at the same time. The order of
the queue should reflect business impact, urgency and response commitments,
not simply who complained first.

This exercise demonstrates the reasoning behind a first-response SLA queue:
classify impact and urgency, assign a priority, calculate the response
deadline, distinguish an imminent deadline from a breach, and record an
acknowledgement separately from resolution. It complements the Windows/AD,
Linux, network and security troubleshooting case studies in this repository.

**Scope:** This is an AI-assisted educational simulator using fictional
tickets, not a ServiceNow or Jira integration, a claim of vendor experience,
or a production ticketing system. The fixed policy below is illustrative,
not an ITIL requirement or an employer's service agreement.

## Concepts and illustrative policy

- **Impact:** the breadth or business significance of the disruption.
  High = substantial service/site impact; medium = a team or meaningful
  workflow; low = limited individual impact.
- **Urgency:** how quickly action is required. Consider the business deadline,
  whether work is blocked and the availability of a workaround.
- **Priority:** the combination of impact and urgency under an approved matrix.
  Validate the initial assessment; don't assume the category alone fixes the
  severity (an individual account issue is not always low priority).
- **First response:** the first meaningful acknowledgement under the local
  policy. It is **not** the time the incident was fixed.
- **Escalation:** communicate and transfer issues according to the approved
  support process when severity, ownership or response commitments require it.

| Impact / urgency | High | Medium | Low |
| --- | --- | --- | --- |
| High | P1 | P2 | P3 |
| Medium | P2 | P3 | P4 |
| Low | P3 | P4 | P4 |

For this lab, one continuous 24-hour clock starts when the ticket is opened.
There are no pauses, holidays or business-hour calendars.

| Priority | First-response target | Warning when remaining time is at most |
| --- | ---: | ---: |
| P1 | 15 minutes | 5 minutes |
| P2 | 60 minutes | 15 minutes |
| P3 | 240 minutes | 60 minutes |
| P4 | 480 minutes | 120 minutes |

The program computes:

```text
deadline = opened_at + target
elapsed = first_response_at - opened_at       (only once responded)
margin = deadline - first_response_at          (responded)
margin = deadline - as_of                      (still waiting)
```

All arithmetic is performed on timezone-aware UTC timestamps. At the exact
deadline, a waiting ticket is `due_now`; a response recorded at that deadline
meets the target. A response even one second late remains a historical
breach, including after the ticket is resolved.

## How the code works

[`scripts/service_desk_triage.py`](../scripts/service_desk_triage.py) validates
the snapshot shape (including duplicate JSON keys and duplicate ticket IDs),
normalizes timestamp offsets to UTC, maps the impact/urgency pair to priority,
then classifies the first-response target from the deadline and the observed
response or evaluation time. It keeps separate lifecycle and SLA states.

```mermaid
flowchart TD
    A[Read normalized JSON] --> B[Validate fields, IDs and times]
    B --> C[Map impact and urgency to P1-P4]
    C --> D[Calculate UTC first-response deadline]
    D --> E{First response recorded?}
    E -->|No| F[Classify on track, due soon, due now or overdue]
    E -->|Yes| G[Classify met or breached]
    F --> H[Sort active first-response queue]
    G --> I[Keep responded or resolved records for review]
    H --> J[Output JSON summary]
    I --> J
```

The active queue contains **only tickets awaiting their first response**.
It sorts P1 before P2/P3/P4, then by earliest deadline, then by ticket ID
within a priority. This is a deliberate teaching policy. A separate
resolution/work-in-progress queue, real-time escalation, ownership and
communications are not modeled.

### Input schema

Use the [synthetic snapshot](../fixtures/service_desk_tickets_synthetic.json)
to see the complete input.

| Field | Meaning |
| --- | --- |
| `as_of` | Snapshot evaluation time; explicit offset and seconds required |
| `tickets` | Array of normalized ticket objects (may be empty) |
| `id` | Unique pseudonymous uppercase ID, 1–32 characters; letters, digits, underscores and hyphens |
| `category` | One of identity, network, endpoint, application, linux, security, other |
| `impact`, `urgency` | high, medium or low |
| `opened_at` | Offset-aware timestamp, no later than the evaluation time |
| `first_response_at` | Optional or null, otherwise between opened_at and the evaluation time |
| `resolved_at` | Optional or null, otherwise between first response and evaluation time |

Timestamps use `YYYY-MM-DDTHH:MM:SSZ` or an explicit offset such as
`2026-01-15T15:30:00+05:30`; naive timestamps and the unknown offset
`-00:00` are rejected. The simulated workflow requires a recorded response
before or at resolution, so closure without response is an input-validation
error, not assumed to mean the response target was met. Other fields
(including free-text personal details) are rejected by the schema.

## Run the sample

From the repository root using Python 3.10 or newer:

```bash
python3 scripts/service_desk_triage.py fixtures/service_desk_tickets_synthetic.json
echo $?
```

The example intentionally exits **1** because there are items to review.
The [generated JSON report](../fixtures/service_desk_triage_report.json)
contains the full reproducible output. Its `sla_margin_seconds` is positive
for time remaining (waiting) or time before deadline at response (responded),
zero at the exact deadline, negative when overdue or responded late.

For the fictional evaluation time of 15 January 2026 at 10:00 UTC, observed
report values are:

| Ticket | Example context (fictional) | Priority | Lifecycle | First-response SLA |
| --- | --- | --- | --- | --- |
| LAB-001 | Site network unavailable | P1 | Awaiting | 5 min overdue |
| LAB-002 | Team access issue | P2 | Awaiting | Due in 5 min |
| LAB-006 | Urgent individual Linux problem | P3 | Awaiting | Due now |
| LAB-003 | Routine endpoint issue | P4 | Awaiting | 6 h remaining |
| LAB-004 | Application outage with a recorded response | P2 | Responded, unresolved | Met; 45 min early |
| LAB-005 | Security review already closed | P3 | Resolved | Historical breach; 10 min late |

Active first-response queue:
`LAB-001 → LAB-002 → LAB-006 → LAB-003`.
Notice especially that LAB-005's late response is recorded, but a resolved
ticket is not redispatched as an unacknowledged incident. LAB-004 meeting its
response target does not establish that its application is working.

### Exit codes

| Code | Interpretation |
| --- | --- |
| 0 | No first-response risk detected by this policy in the input |
| 1 | At least one due-soon, due-now, overdue or historically breached first-response target needs review |
| 2 | Invalid input/arguments, unreadable file or invalid timestamp |

Exit 0 never means all incidents are resolved, that all SLAs are met, or that
the associated systems are healthy. It applies only to the supplied data,
the lab's first-response policy and the evaluation time.

## Your 20-minute hands-on lab

This exercise uses a temporary copy of a fictional snapshot. No real tickets,
credentials, network services or ITSM accounts are touched. Use Bash in an
authorized Linux VM, WSL or Kali lab. Windows users can run the same Python CLI
from PowerShell with adjusted shell syntax. The timestamps below are simulated,
not actual case history.

### 1. Reproduce the initial queue (5 minutes)

```bash
python3 -m unittest discover -s tests -p 'test_service_desk_triage.py' -v

lab_dir="$(mktemp -d)"
cp fixtures/service_desk_tickets_synthetic.json "$lab_dir/tickets.json"
python3 scripts/service_desk_triage.py "$lab_dir/tickets.json" > "$lab_dir/before.json"
echo $?
```

Check the summary and queue without exposing any real system data:

```bash
python3 - "$lab_dir/before.json" <<'PY'
import json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_text())
print(report["summary"])
print(report["first_response_queue"])
for row in report["tickets"]:
    print(row["id"], row["priority"], row["sla_state"], row["sla_margin_seconds"])
PY
```

Success: four waiting tickets; LAB-001 is overdue, LAB-002 due soon,
LAB-006 due now and LAB-005 breached historically. The exit code is 1.

### 2. Advance the virtual clock (4 minutes)

```bash
python3 scripts/service_desk_triage.py "$lab_dir/tickets.json" \
  --as-of 2026-01-15T10:06:00Z > "$lab_dir/no-action.json"
```

With no simulated action, LAB-002 and LAB-006 are now also overdue
(three waiting overdue tickets in total). The earlier recorded response
and resolution remain unchanged. Real tickets should never be backdated
or edited to conceal an SLA breach.

### 3. Simulate timely responses in a separate scenario (6 minutes)

In an alternative fictional timeline, record a first response at 10:03
for LAB-002 and exactly 10:00 for LAB-006, then evaluate at 10:06:

```bash
python3 - "$lab_dir/tickets.json" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
snapshot = json.loads(p.read_text())
snapshot["as_of"] = "2026-01-15T10:06:00Z"
responses = {
    "LAB-002": "2026-01-15T10:03:00Z",
    "LAB-006": "2026-01-15T10:00:00Z",
}
for ticket in snapshot["tickets"]:
    if ticket["id"] in responses:
        ticket["first_response_at"] = responses[ticket["id"]]
p.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
PY
python3 scripts/service_desk_triage.py "$lab_dir/tickets.json" > "$lab_dir/after.json"
echo $?
python3 - "$lab_dir/after.json" <<'PY'
import json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_text())
print(report["summary"])
print(report["first_response_queue"])
rows = {row["id"]: row for row in report["tickets"]}
assert report["first_response_queue"] == ["LAB-001", "LAB-003"]
assert rows["LAB-002"]["sla_state"] == "met"
assert rows["LAB-006"]["sla_state"] == "met"
assert rows["LAB-006"]["sla_margin_seconds"] == 0
assert rows["LAB-005"]["sla_state"] == "breached"
assert rows["LAB-001"]["sla_state"] == "overdue"
assert rows["LAB-002"]["lifecycle"] == "responded_unresolved"
print("PASS: timely acknowledgement changes queue, not resolution history.")
PY
```

Success: two waiting tickets, three met responses, one overdue waiting
ticket and one historical late response; the exit code remains 1 because
both review items persist.

### 4. Add your own evidence (5 minutes)

Write a short self-authored note with the date you actually performed
the exercise, your before/after queue results, why the deadline boundary
matters and the distinction between the first response and resolution.
If you have an authorized lab problem of your own, you can also practice
writing a simulated support ticket with a fictitious ID, your actual
non-sensitive diagnostic action and the observed result. Do not claim
a production outage, independently observed result or completed fix
unless it actually happened. Publish only pseudonymous lab identifiers
and redacted summaries; never publish real customer tickets, hostnames,
IP addresses, raw logs, account data or personal timestamps from other
people's tickets.

## Interview practice

**Question:** A site-wide network outage is reported while you are
handling a routine single-user printer issue. What do you do?

**Answer:** I confirm the affected scope and actual urgency, follow the
organization's impact/urgency matrix, acknowledge the high-impact
incident within its response target, collect safe initial evidence and
escalate to the responsible team if needed. I keep affected users and
the ticket updated. A first acknowledgement is not a resolution; I only
record a fix when it has been verified. I do not ignore lower-priority
tickets or conceal missed targets.

## Limitations

- One fictional policy uses elapsed 24x7 time, not a real contracted
  SLA calendar; it has no pauses, time-zone-specific working schedules,
  holidays, reopens, priority changes, assignments or resolution SLA.
- Priority classification depends on supplied impact/urgency; the tool
  does not discover actual outages or autonomously escalate cases.
- The program accepts normalized JSON only, does not collect real
  ticket data, and does not contact a vendor platform or update any
  external system. No vendor credential, enterprise deployment or
  professional tool experience is claimed.

## Validation and attribution

The simulator, synthetic input, expected report, tests and documentation
were prepared with AI assistance for Jils Roy's study portfolio. The
sample report was generated by executing the program in a separate
Python 3.12.16 Linux validation environment on 10 December 2026.
The focused suite passed **24 tests**; the full repository suite passed **119 tests** (95 existing + 24 new).
The focused suite exercised priority combinations, time-zone conversion,
deadline and warning boundaries, historical breaches, queue ordering,
invalid data, deterministic output and CLI exit codes. This does not
claim that Jils independently completed the hands-on exercise or used
a commercial ITSM system in production.

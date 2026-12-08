# Switch port and VLAN drift audit

[Back to portfolio](../README.md) · [Network support runbook](network-support.md)

## Why this matters

**Scenario (fictional):** A store's point-of-sale terminal loses network connectivity even
though its switch port shows a link. Another group of devices cannot communicate across
an inter-switch trunk. Network support should distinguish a physical/link problem from a
configuration problem before changing DHCP, DNS, routes or firewall policies.

A switch's administrative state is the configured enable/disable state. Its operational link
state describes whether the interface has an active link. A link that is up does not prove
that frames are forwarded in the right VLAN.

- An access port normally connects an endpoint to a single access VLAN.
- An 802.1Q trunk carries traffic from multiple VLANs. The configured allowed list limits
  which VLANs may traverse it; a VLAN may still be inactive or blocked by spanning tree.
- A native VLAN setting commonly determines how untagged frames are classified on a
  trunk. Tagging behavior and supported options vary by platform. Mismatched native
  VLANs can lead to incorrect VLAN classification.
- An unused enabled access port may be legitimately link-down. An intentionally disabled
  port should not be treated as a cable fault.

This exercise compares a **known intended configuration (baseline)** with a normalized
**observed snapshot**. Drift means a difference from the baseline; it is evidence for
investigation, not proof of root cause, unauthorized activity or an outage.

## The implementation

[`scripts/switch_port_audit.py`](../scripts/switch_port_audit.py) is an offline Python 3.10+
utility. It uses only the standard library and does not connect to devices, collect
credentials, run remote commands or change configurations.

1. Validate both port lists and the mode-specific fields. Normalize interface-name case
   and sort allowed VLAN IDs. Reject ambiguous duplicates and inconsistent state.
2. Match baseline port names to observed port names. Report missing observations and ports
   without a baseline rather than silently skipping them.
3. Compare administrative state, required link state, and access/trunk configuration.
   Check VLAN fields only when the modes match. Compare trunk VLAN sets in both directions
   to find missing and unexpected VLANs, not just a different list length.
4. Produce deterministically ordered JSON, with an expected value, observed value, and
   suggested next check for each finding.

The tool deliberately does not label every mismatch as an outage or assign a universal
incident severity. A support engineer should consider affected services, change history
and blast radius.

## Reproduce the synthetic example

From the repository root (Linux or another shell with Python 3.10+):

```bash
python3 scripts/switch_port_audit.py fixtures/switch_ports_synthetic.json
echo $?
python3 -m unittest discover -s tests -p 'test_switch_port_audit.py' -v
```

The initial command exits with **1** by design: the [fictional snapshot](../fixtures/switch_ports_synthetic.json)
has nine findings across eight intended ports and eight observations, with seven
matched ports and two matched ports without findings. See the
[actual generated JSON](../fixtures/switch_port_report.json).

| Fictional port | Findings | Interpretation and next check |
| --- | --- | --- |
| Gi1/0/1 | Access VLAN 10 expected, 20 observed; link up | Check the approved VLAN and endpoint membership; a working link does not imply correct IP connectivity. |
| Gi1/0/2 | Link expected up, link down; admin enabled | Inspect cable, endpoint power and link indicators; verify port errors in the authorized lab. |
| Gi1/0/3 | No finding; idle port is link down | Required-link policy is false. |
| Gi1/0/4 | No finding; deliberately disabled port | Do not enable it without an approved reason. |
| Gi1/0/5 | Access expected, trunk observed | Confirm connection purpose and change history; mode-specific VLAN comparisons are withheld. |
| Gi1/0/6 | No observation | Collect missing evidence; do not assume the port is healthy or unused. |
| Gi1/0/7 | No corresponding baseline entry | Identify and confirm approved configuration before treating it as a problem. |
| Gi1/0/8 | Expected enabled, observed disabled | Review shutdown state and change record before testing a cable. |
| Gi1/0/24 | Native VLAN 99 expected, 1 observed; allowed VLAN 20 missing; extra VLANs 1 and 30 | Compare both ends of the trunk, active VLANs and the approved allowed list; a shared uplink can affect multiple clients. |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | No findings in this particular baseline comparison. Not a connectivity or security guarantee. |
| 1 | Valid input; one or more differences or missing observations need review. |
| 2 | Unreadable or invalid input, or command-line usage error. Resolve the input problem before drawing conclusions. |

## Input format

The fixture is a single JSON object containing `baseline` (a nonempty list) and
`observed` (a list, possibly empty). Each entry refers to one interface on one switch.
Use consistently normalized names: case is ignored, but `Gi1/0/1` and
`GigabitEthernet1/0/1` are different identifiers to this program.

| Field | Baseline | Observed |
| --- | --- | --- |
| `port` | Interface name | Same normalized name |
| `mode` | `"access"` or `"trunk"` | Same vocabulary |
| `admin_up` | JSON boolean | JSON boolean |
| `require_link_up` | JSON boolean: true only if link must be active | Not used |
| `link_up` | Not used | JSON boolean |
| `access_vlan` | Access ports only: integer 1–4094 | Access ports only |
| `native_vlan` | Trunk ports only: integer 1–4094 | Trunk ports only |
| `allowed_vlans` | Trunk ports only: explicit list of distinct integers 1–4094 | Trunk ports only |

An empty allowed list represents no allowed VLANs rather than missing information.
Expand ranges and vendor-specific keywords into explicit IDs before use. The numeric
range is a simplified model, not a guarantee that a given platform permits every ID.
The tool rejects unknown fields, missing fields, repeated port names, duplicate JSON keys,
invalid VLAN values, and link-up/required-link-up on an administratively disabled port.
It treats access and trunk modes as known normalized modes, not dynamic negotiation.

## Hands-on exercise — about 20 minutes

**Requirements:** Your own computer or authorized Kali/Ubuntu VM, Python 3.10+, and a
copy of this repository. No network equipment, administrator privileges, or installations
are required. All changes below are to a temporary synthetic JSON file, not a device.

### 1. Investigate before correcting (5 minutes)

Run the sample as above. Explain why Gi1/0/1 can be link-up and still in the wrong VLAN,
why Gi1/0/4 should not trigger an unplugged-cable alert, and why a missing allowed VLAN on
a trunk could affect multiple endpoints. Note the initial finding count: **9**.

### 2. Simulate two configuration corrections (7 minutes)

Work in a temporary directory, keeping the committed fixture unchanged. The following
commands represent approved values in the exercise, not changes to real switch settings:

```bash
LAB_DIR=$(mktemp -d)
python3 - "$LAB_DIR" <<'PY'
import json
import sys
from pathlib import Path

data = json.loads(Path("fixtures/switch_ports_synthetic.json").read_text())
for port in data["observed"]:
    if port["port"] == "Gi1/0/1":
        port["access_vlan"] = 10
    elif port["port"] == "Gi1/0/24":
        port["native_vlan"] = 99
        port["allowed_vlans"] = [10, 20, 99]
Path(sys.argv[1], "corrected.json").write_text(json.dumps(data, indent=2) + "\n")
PY
python3 scripts/switch_port_audit.py "$LAB_DIR/corrected.json" > "$LAB_DIR/corrected-report.json"
echo "Audit exit: $?"
python3 - "$LAB_DIR/corrected-report.json" <<'PY'
import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
print("Remaining findings:", report["finding_count"])
for finding in report["findings"]:
    print(finding["port"], finding["code"])
PY
```

**Success check:** Exit 1, five remaining findings. The access-VLAN finding and the
three trunk findings are gone; the expected link-down, mode drift, missing observation,
unbaselined port and administrative mismatch remain. Do not assume the other issues are fixed.

### 3. Test a completely matching snapshot (5 minutes)

Create a synthetic observation from the baseline. This is a control case for the
comparison algorithm, **not** a claimed successful repair:

```bash
python3 - "$LAB_DIR" <<'PY'
import json
import sys
from pathlib import Path

data = json.loads(Path("fixtures/switch_ports_synthetic.json").read_text())
data["observed"] = []
for plan in data["baseline"]:
    port = plan.copy()
    port["link_up"] = port.pop("require_link_up")
    data["observed"].append(port)
Path(sys.argv[1], "matching.json").write_text(json.dumps(data, indent=2) + "\n")
PY
python3 scripts/switch_port_audit.py "$LAB_DIR/matching.json"
echo "Audit exit: $?"
python3 -m unittest discover -s tests -p 'test_switch_port_audit.py' -v
```

**Success check:** The matching case has `"status": "no_findings"`,
`"finding_count": 0`, eight matched ports without findings, and exit 0. All 25
switch-port tests should pass.

### 4. Interview practice (3 minutes)

**Question:** A user says their PC cannot reach the network. The switch port is up.
What would you investigate next?

**Answer:** I would check whether the port is administratively enabled, verify the
approved access VLAN, and confirm that the VLAN exists and the intended path is forwarding.
If the path crosses a trunk, I would check the allowed and native VLAN configuration at
both ends. I would then check the client's IP address, subnet, DHCP lease, gateway, and DNS
as appropriate. I would document my observations, confirm the impact and escalate or apply
only an approved correction, then verify the service again.

## Limitations and independent evidence

- This models configuration and link state **on a single switch**, not a topology.
  It does not parse device CLI output, operate a Meraki dashboard, test packet forwarding,
  evaluate STP, LACP, routing, NAT, ACLs, authentication, error counters, or firewall rules.
- It assumes that the baseline is approved and the observation is complete, current and
  accurately normalized. The presence of an observed port does not establish what is
  connected to it. Missing/excess VLANs indicate drift, not exploitation or a guaranteed fault.
- Collect configuration and operational status only in environments you own or have
  permission to administer. For real troubleshooting, gather interface status, access
  VLAN, trunk configuration, and both-end context; do not paste raw exports into the
  portfolio. Never bulk-enable ports or blindly apply the baseline.

**Evidence status (8 December 2026):** The Python utility, tests, fictional fixture,
and runbook were prepared with AI assistance. In a separate Python 3.12.16 validation
environment, 25 new tests and all 49 previous portfolio tests passed. The original,
partially corrected, and matching synthetic snapshots were executed, producing
9, 5, and 0 findings respectively. No live switch, production outage or independent
lab execution by the portfolio owner is claimed here.

**Next independent task:** In your own isolated switch simulator or authorized lab,
identify one fictional access port whose observed VLAN differs from its intended VLAN.
Build your own small normalized fixture using invented names and safe VLAN IDs, run the
script, and record the real before/after result in a short lab note (date, commands,
finding, your diagnosis, and verification). If using only JSON rather than hardware,
label the exercise as a simulation. Publish only sanitized findings and your explanation;
do not include device hostnames, serial numbers, MAC/IP addresses, real configuration,
screenshots of customer systems, or credentials.

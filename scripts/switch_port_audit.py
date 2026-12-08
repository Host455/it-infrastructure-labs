"""Compare intended and observed settings for one fictional switch, offline."""

import argparse
import json
import re
import sys
from pathlib import Path


PORT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_./-]{0,63}")
NEXT_CHECK = {
    "missing_observation": "Collect the missing interface's status and configuration.",
    "unbaselined_port": "Confirm the port's purpose and approved configuration.",
    "admin_state_mismatch": "Check intended shutdown state and the change record.",
    "expected_link_down": "Check the connected device, cable, link LEDs and interface errors.",
    "port_mode_mismatch": "Confirm whether the connection should be access or trunk.",
    "access_vlan_mismatch": "Check the endpoint's approved access VLAN and VLAN membership.",
    "native_vlan_mismatch": "Compare native VLAN settings at both ends of the trunk.",
    "missing_allowed_vlans": "Check the allowed VLAN list at both ends of the trunk.",
    "unexpected_allowed_vlans": "Confirm whether the extra VLANs are authorized on the trunk.",
}


def require_fields(value: object, fields: set[str], label: str) -> dict:
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError(f"{label} requires exactly: {', '.join(sorted(fields))}")
    return value


def boolean(value: object, label: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{label} must be a JSON boolean")
    return value


def vlan(value: object, label: str) -> int:
    if type(value) is not int or not 1 <= value <= 4094:
        raise ValueError(f"{label} must be an integer between 1 and 4094")
    return value


def allowed_vlans(value: object, label: str) -> list[int]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list of VLAN IDs")
    ids = [vlan(item, label) for item in value]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{label} must not contain duplicate VLAN IDs")
    return sorted(ids)


def parse_ports(records: object, *, baseline: bool) -> dict[str, dict]:
    section = "baseline" if baseline else "observed"
    link_field = "require_link_up" if baseline else "link_up"
    if not isinstance(records, list) or (baseline and not records):
        raise ValueError(f"{section} must be {'a nonempty' if baseline else 'a'} list")
    ports = {}
    for index, entry in enumerate(records, 1):
        label = f"{section} port {index}"
        if not isinstance(entry, dict):
            raise ValueError(f"{label} must be an object")
        mode = entry.get("mode")
        fields = {"port", "mode", "admin_up", link_field}
        if mode == "access":
            fields.add("access_vlan")
        elif mode == "trunk":
            fields.update({"native_vlan", "allowed_vlans"})
        else:
            raise ValueError(f"{label}.mode must be access or trunk")
        require_fields(entry, fields, label)
        name = entry["port"]
        if not isinstance(name, str) or PORT_NAME.fullmatch(name) is None:
            raise ValueError(f"{label}.port is not a valid normalized interface name")
        key = name.casefold()
        if key in ports:
            raise ValueError(f"{section} contains a duplicate interface name")
        admin = boolean(entry["admin_up"], f"{label}.admin_up")
        link = boolean(entry[link_field], f"{label}.{link_field}")
        if not admin and link:
            raise ValueError(f"{label}: {link_field} cannot be true when admin_up is false")
        parsed = {"port": name, "mode": mode, "admin_up": admin, link_field: link}
        if mode == "access":
            parsed["access_vlan"] = vlan(entry["access_vlan"], f"{label}.access_vlan")
        else:
            parsed["native_vlan"] = vlan(entry["native_vlan"], f"{label}.native_vlan")
            parsed["allowed_vlans"] = allowed_vlans(entry["allowed_vlans"], f"{label}.allowed_vlans")
        ports[key] = parsed
    return ports


def audit_snapshot(snapshot: object) -> dict:
    """Return deterministic review findings; do not connect to or change a device."""
    spec = require_fields(snapshot, {"baseline", "observed"}, "snapshot")
    baseline = parse_ports(spec["baseline"], baseline=True)
    observed = parse_ports(spec["observed"], baseline=False)
    findings = []
    matched = set(baseline) & set(observed)
    clean = 0

    def add(port, code, expected, actual, **detail):
        findings.append({
            "port": port, "code": code, "expected": expected, "observed": actual,
            **detail, "next_check": NEXT_CHECK[code],
        })

    for key in sorted(set(baseline) | set(observed)):
        plan, actual = baseline.get(key), observed.get(key)
        if plan is None:
            add(actual["port"], "unbaselined_port", "port in approved baseline", "present without baseline")
            continue
        port = plan["port"]
        if actual is None:
            add(port, "missing_observation", "observed port entry", None)
            continue
        original_count = len(findings)
        if plan["admin_up"] != actual["admin_up"]:
            add(port, "admin_state_mismatch", plan["admin_up"], actual["admin_up"])
        # A disabled port needs an admin-state review, not an immediate cable diagnosis.
        if plan["require_link_up"] and actual["admin_up"] and not actual["link_up"]:
            add(port, "expected_link_down", True, False)

        if plan["mode"] != actual["mode"]:
            # Access and trunk fields are not comparable across mismatched modes.
            add(port, "port_mode_mismatch", plan["mode"], actual["mode"])
        elif plan["mode"] == "access":
            if plan["access_vlan"] != actual["access_vlan"]:
                add(port, "access_vlan_mismatch", plan["access_vlan"], actual["access_vlan"])
        else:
            if plan["native_vlan"] != actual["native_vlan"]:
                add(port, "native_vlan_mismatch", plan["native_vlan"], actual["native_vlan"])
            intended, current = plan["allowed_vlans"], actual["allowed_vlans"]
            missing = sorted(set(intended) - set(current))
            extra = sorted(set(current) - set(intended))
            if missing:
                add(port, "missing_allowed_vlans", intended, current, affected_vlans=missing)
            if extra:
                add(port, "unexpected_allowed_vlans", intended, current, affected_vlans=extra)
        if len(findings) == original_count:
            clean += 1

    return {
        "status": "needs_review" if findings else "no_findings",
        "baseline_ports": len(baseline),
        "observed_ports": len(observed),
        "matched_ports": len(matched),
        "matched_ports_without_findings": clean,
        "finding_count": len(findings),
        "findings": findings,
    }


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    """Reject ambiguous JSON keys rather than silently accepting the last value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="normalized synthetic JSON snapshot")
    args = parser.parse_args(argv)
    try:
        document = json.loads(args.snapshot.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        report = audit_snapshot(document)
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, (OSError, UnicodeError)):
            print("Input error: snapshot could not be read as UTF-8", file=sys.stderr)
        else:
            print(f"Input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

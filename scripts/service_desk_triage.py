"""Read-only first-response SLA and incident-priority simulator for lab tickets."""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


# Training policy only: an actual organization's matrix and SLA contract may differ.
PRIORITY_MATRIX = {
    ("high", "high"): "P1", ("high", "medium"): "P2", ("high", "low"): "P3",
    ("medium", "high"): "P2", ("medium", "medium"): "P3", ("medium", "low"): "P4",
    ("low", "high"): "P3", ("low", "medium"): "P4", ("low", "low"): "P4",
}
TARGET_MINUTES = {"P1": 15, "P2": 60, "P3": 240, "P4": 480}
WARNING_MINUTES = {"P1": 5, "P2": 15, "P3": 60, "P4": 120}
CATEGORIES = {"identity", "network", "endpoint", "application", "linux", "security", "other"}
LEVELS = {"high", "medium", "low"}
SLA_STATES = ("on_track", "due_soon", "due_now", "overdue", "met", "breached")
LIFECYCLE_STATES = ("awaiting_first_response", "responded_unresolved", "resolved")
TICKET_ID = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,31}")
# Require explicit seconds and time-zone offset. Reject the unknown offset -00:00.
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def require_fields(value, required, optional, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    if not required <= value.keys() or not value.keys() <= required | optional:
        raise ValueError(
            f"{label} requires fields: {', '.join(sorted(required))}; "
            f"optional: {', '.join(sorted(optional)) or 'none'}; no other fields"
        )
    return value


def choice(value, choices, label):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label} must be one of: {', '.join(sorted(choices))}")
    return value


def parse_time(value, label):
    """Normalize a second-precision, offset-aware ISO 8601 timestamp to UTC."""
    if (not isinstance(value, str) or TIMESTAMP.fullmatch(value) is None
            or value.endswith("-00:00")):
        raise ValueError(f"{label} requires YYYY-MM-DDTHH:MM:SSZ or an explicit offset")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{label} is not a valid timestamp") from exc


def utc_text(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z") if value is not None else None


def seconds(delta):
    # Input timestamps have second precision, so this conversion is exact.
    return delta.days * 86400 + delta.seconds


def unique_object(pairs):
    """Reject duplicate JSON keys instead of silently accepting the last value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key in JSON object")
        result[key] = value
    return result


def next_step(sla_state, lifecycle):
    if sla_state == "overdue":
        return "Acknowledge and escalate according to local policy; record the missed first-response target."
    if sla_state == "due_now":
        return "Respond now: the first-response deadline has been reached."
    if sla_state == "due_soon":
        return "Prioritize the first response before its deadline."
    if sla_state == "on_track":
        return "Triage in priority order and respond before the deadline."
    if sla_state == "breached":
        if lifecycle == "resolved":
            return "Review the historical late response; the ticket is not in the active response queue."
        return "Record the late response; continue troubleshooting and follow local escalation policy."
    if lifecycle == "resolved":
        return "No first-response action needed; retain the closure evidence."
    return "Continue troubleshooting; first response is not resolution."


def classify_ticket(raw, as_of, index):
    label = f"ticket {index}"
    t = require_fields(
        raw, {"id", "category", "impact", "urgency", "opened_at"},
        {"first_response_at", "resolved_at"}, label,
    )
    ticket_id = t["id"]
    if not isinstance(ticket_id, str) or TICKET_ID.fullmatch(ticket_id) is None:
        raise ValueError(f"{label}.id must be a normalized uppercase lab identifier (1-32 characters)")
    category = choice(t["category"], CATEGORIES, f"{label}.category")
    impact = choice(t["impact"], LEVELS, f"{label}.impact")
    urgency = choice(t["urgency"], LEVELS, f"{label}.urgency")
    opened = parse_time(t["opened_at"], f"{label}.opened_at")
    responded = (
        None if t.get("first_response_at") is None
        else parse_time(t["first_response_at"], f"{label}.first_response_at")
    )
    resolved = (
        None if t.get("resolved_at") is None
        else parse_time(t["resolved_at"], f"{label}.resolved_at")
    )

    if opened > as_of:
        raise ValueError(f"{label} opens after as_of")
    if responded is not None and not opened <= responded <= as_of:
        raise ValueError(f"{label}.first_response_at must be between opened_at and as_of")
    if resolved is not None and (responded is None or not responded <= resolved <= as_of):
        raise ValueError(f"{label}.resolved_at requires an earlier or equal first response and cannot exceed as_of")

    priority = PRIORITY_MATRIX[(impact, urgency)]
    target = TARGET_MINUTES[priority]
    warning = WARNING_MINUTES[priority]
    try:
        deadline = opened + timedelta(minutes=target)
    except OverflowError as exc:
        raise ValueError(f"{label} deadline is outside the supported date range") from exc

    margin = seconds(deadline - (responded if responded is not None else as_of))
    if responded is None:
        lifecycle = "awaiting_first_response"
        if margin < 0:
            sla_state = "overdue"
        elif margin == 0:
            sla_state = "due_now"
        elif margin <= warning * 60:
            sla_state = "due_soon"
        else:
            sla_state = "on_track"
        response_seconds = None
        waiting_seconds = seconds(as_of - opened)
    else:
        lifecycle = "resolved" if resolved is not None else "responded_unresolved"
        sla_state = "met" if margin >= 0 else "breached"
        response_seconds = seconds(responded - opened)
        waiting_seconds = None

    return {
        "id": ticket_id,
        "category": category,
        "impact": impact,
        "urgency": urgency,
        "priority": priority,
        "lifecycle": lifecycle,
        "sla_state": sla_state,
        "opened_at_utc": utc_text(opened),
        "first_response_at_utc": utc_text(responded),
        "resolved_at_utc": utc_text(resolved),
        "deadline_utc": utc_text(deadline),
        "target_minutes": target,
        "warning_minutes": warning,
        "first_response_seconds": response_seconds,
        "waiting_seconds": waiting_seconds,
        "sla_margin_seconds": margin,
        "suggested_next_step": next_step(sla_state, lifecycle),
    }


def analyze_snapshot(snapshot, *, as_of_override=None):
    """Return a deterministic snapshot report without changing any ticket."""
    data = require_fields(snapshot, {"as_of", "tickets"}, set(), "snapshot")
    as_of = parse_time(data["as_of"], "as_of")
    if as_of_override is not None:
        as_of = parse_time(as_of_override, "--as-of")
    if not isinstance(data["tickets"], list):
        raise ValueError("tickets must be a JSON array")

    rows = []
    seen = set()
    for index, raw in enumerate(data["tickets"], 1):
        row = classify_ticket(raw, as_of, index)
        if row["id"] in seen:
            raise ValueError("duplicate ticket id")
        seen.add(row["id"])
        rows.append(row)

    rows.sort(key=lambda t: t["id"])
    queue = sorted(
        (row for row in rows if row["lifecycle"] == "awaiting_first_response"),
        key=lambda t: (t["priority"], parse_time(t["deadline_utc"], "deadline"), t["id"]),
    )
    lifecycle_counts = {k: sum(t["lifecycle"] == k for t in rows) for k in LIFECYCLE_STATES}
    sla_counts = {k: sum(t["sla_state"] == k for t in rows) for k in SLA_STATES}
    risk = any(sla_counts[k] for k in ("due_soon", "due_now", "overdue", "breached"))

    return {
        "policy": "illustrative_24x7_first_response",
        "as_of_utc": utc_text(as_of),
        "status": "needs_review" if risk else "no_first_response_risk_detected",
        "summary": {"tickets": len(rows), **lifecycle_counts, **sla_counts},
        "first_response_queue": [t["id"] for t in queue],
        "tickets": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Normalized synthetic ticket JSON file")
    parser.add_argument("--as-of", help="Override the snapshot evaluation timestamp (offset required)")
    args = parser.parse_args(argv)
    try:
        with args.snapshot.open(encoding="utf-8") as stream:
            snapshot = json.load(stream, object_pairs_hook=unique_object)
        result = analyze_snapshot(snapshot, as_of_override=args.as_of)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 1 if result["status"] == "needs_review" else 0


if __name__ == "__main__":
    sys.exit(main())

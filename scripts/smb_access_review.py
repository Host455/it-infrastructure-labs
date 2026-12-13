"""Explain fictional SMB and NTFS read/write decisions from a normalized plan."""

import argparse
import json
from pathlib import Path
import re
import sys


ACTIONS = {"read", "write"}
PATHS = {"smb", "local"}
DECISIONS = {"allow", "deny"}


def fields(value, expected, label):
    if not isinstance(value, dict) or value.keys() != expected:
        raise ValueError(f"{label} requires exactly these fields: {', '.join(sorted(expected))}")


def alias(value, prefix):
    return isinstance(value, str) and re.fullmatch(fr"{prefix}-[a-z0-9][a-z0-9-]{{0,29}}", value)


def unique_choices(values, allowed, label):
    if not isinstance(values, list) or any(type(v) is not str or v not in allowed for v in values):
        raise ValueError(f"{label} contains an unknown or invalid value")
    if len(values) != len(set(values)):
        raise ValueError(f"{label} contains a duplicate")


def read_plan(path):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("plan contains a duplicate JSON key")
            result[key] = value
        return result

    plan = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    fields(plan, {"groups", "users", "share_allows", "ntfs_allows", "requests"}, "plan")
    groups = plan["groups"]
    if not isinstance(groups, list) or any(not alias(group, "g") for group in groups):
        raise ValueError("groups must be a list of fictional g- aliases")
    unique_choices(groups, set(groups), "groups")
    users = plan["users"]
    if not isinstance(users, dict) or not users:
        raise ValueError("users must be a nonempty map from user aliases to group lists")
    for user, memberships in users.items():
        if not alias(user, "u"):
            raise ValueError("users must use fictional u- aliases")
        unique_choices(memberships, set(groups), "user group list")
    principals = set(users) | set(groups)
    for layer in ("share_allows", "ntfs_allows"):
        rules = plan[layer]
        if not isinstance(rules, dict):
            raise ValueError(f"{layer} must map principals to allowed actions")
        for principal, actions in rules.items():
            if principal not in principals:
                raise ValueError(f"{layer} references an undeclared principal")
            unique_choices(actions, ACTIONS, layer)

    requests = plan["requests"]
    if not isinstance(requests, list) or not requests:
        raise ValueError("requests must be a nonempty list")
    request_ids = set()
    for request in requests:
        fields(request, {"id", "user", "path", "action", "expected"}, "request")
        name = request["id"]
        if not alias(name, "r") or name in request_ids:
            raise ValueError("requests must use unique r- aliases")
        request_ids.add(name)
        for key, allowed in (("user", users), ("path", PATHS), ("action", ACTIONS), ("expected", DECISIONS)):
            if type(request[key]) is not str or request[key] not in allowed:
                raise ValueError(f"request {name} has an unknown or invalid {key}")
    return plan


def matching_grants(rules, principals, action):
    """Return every principal in the request's modeled token granting this action."""
    return sorted(principal for principal in principals if action in rules.get(principal, ()))


def evaluate_request(plan, request):
    user, path, action = (request[key] for key in ("user", "path", "action"))
    principals = {user, *plan["users"][user]}
    share = matching_grants(plan["share_allows"], principals, action) if path == "smb" else None
    ntfs = matching_grants(plan["ntfs_allows"], principals, action)
    blocked_by = []
    if share == []:
        blocked_by.append("share")
    if not ntfs:
        blocked_by.append("ntfs")
    decision = "deny" if blocked_by else "allow"
    if decision == request["expected"]:
        finding = "expected"
    elif decision == "allow":
        finding = "unexpected_allow"
    else:
        finding = "unexpected_deny"
    return {
        **request,
        "decision": decision,
        "finding": finding,
        "blocked_by": blocked_by,
        "share_granted_by": share,
        "ntfs_granted_by": ntfs,
    }


def review(plan):
    results = [evaluate_request(plan, request) for request in plan["requests"]]
    counts = {label: sum(row["finding"] == label for row in results)
              for label in ("expected", "unexpected_allow", "unexpected_deny")}
    return {"model": "allow-only-read-write", "counts": counts, "requests": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="JSON file containing the fictional access plan")
    args = parser.parse_args(argv)
    try:
        report = review(read_plan(args.plan))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(report["counts"]["unexpected_allow"] + report["counts"]["unexpected_deny"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())

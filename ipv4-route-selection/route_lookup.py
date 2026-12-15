"""Explain IPv4 route choices from a local JSON training fixture."""

import argparse
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import sys


@dataclass(frozen=True)
class Route:
    prefix: IPv4Network
    via: IPv4Address | None
    interface: str
    metric: int

    @property
    def rank(self) -> tuple[int, int]:
        return (-self.prefix.prefixlen, self.metric)

    def record(self):
        return {
            "prefix": str(self.prefix),
            "via": str(self.via) if self.via is not None else None,
            "interface": self.interface,
            "metric": self.metric,
        }


def address(value):
    if not isinstance(value, str):
        raise ValueError("Addresses must be IPv4 strings.")
    try:
        return IPv4Address(value)
    except ValueError:
        raise ValueError("Invalid IPv4 address.") from None


def load_snapshot(data):
    if not isinstance(data, dict) or set(data) != {"routes", "destinations"}:
        raise ValueError("Expected a JSON object with routes and destinations.")
    if not isinstance(data["routes"], list):
        raise ValueError("Routes must be an array.")
    if not isinstance(data["destinations"], list) or not data["destinations"]:
        raise ValueError("Destinations must be a nonempty array.")

    routes = []
    for raw in data["routes"]:
        if not isinstance(raw, dict) or set(raw) != {"prefix", "via", "interface", "metric"}:
            raise ValueError("Each route needs prefix, via, interface, and metric.")
        prefix = raw["prefix"]
        if not isinstance(prefix, str) or not re.fullmatch(r"[0-9.]+/[0-9]{1,2}", prefix):
            raise ValueError("Route prefixes must be IPv4 CIDR strings.")
        try:
            network = IPv4Network(prefix, strict=True)
        except ValueError:
            raise ValueError("Invalid network prefix or host bits set.") from None
        interface = raw["interface"]
        if not isinstance(interface, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", interface):
            raise ValueError("Invalid lab interface name.")
        metric = raw["metric"]
        if type(metric) is not int or not 0 <= metric <= 4294967295:
            raise ValueError("Metric must be an unsigned 32-bit integer.")
        gateway = None if raw["via"] is None else address(raw["via"])
        routes.append(Route(network, gateway, interface, metric))
    if len(routes) != len(set(routes)):
        raise ValueError("Duplicate route rows.")

    return routes, [address(value) for value in data["destinations"]]


def lookup(routes, destination, down):
    matching = sorted(
        (route for route in routes if destination in route.prefix),
        key=lambda route: (route.rank, route.interface, str(route.via)),
    )
    eligible = [route for route in matching if route.interface not in down]
    best = eligible[0] if eligible else None
    winners = [route for route in eligible if route.rank == best.rank] if best else []
    selected = winners[0] if len(winners) == 1 else None
    if selected:
        status = "selected"
    elif winners:
        status = "equal_cost"
    else:
        status = "no_route"

    candidates = []
    for route in matching:
        if route.interface in down:
            reason = "interface_down"
        elif route == selected:
            reason = "selected"
        elif route in winners:
            reason = "equal_cost"
        elif route.prefix.prefixlen < best.prefix.prefixlen:
            reason = "less_specific"
        else:
            reason = "higher_metric"
        candidates.append({**route.record(), "decision": reason})
    return {
        "destination": str(destination),
        "status": status,
        "selected": selected.record() if selected else None,
        "candidates": candidates,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--down", action="append", default=[], metavar="INTERFACE",
                        help="Exclude routes via a simulated down interface (repeatable)")
    args = parser.parse_args(argv)

    try:
        routes, destinations = load_snapshot(json.loads(args.snapshot.read_text(encoding="utf-8")))
        down = set(args.down)
        if down - {route.interface for route in routes}:
            raise ValueError("A --down interface does not occur in the snapshot.")
    except (OSError, UnicodeError):
        parser.error("Cannot read the snapshot as a UTF-8 file.")
    except ValueError as exc:
        parser.error(str(exc))

    results = [lookup(routes, destination, down) for destination in destinations]
    print(json.dumps({"down_interfaces": sorted(down), "lookups": results}, indent=2))
    return int(any(result["status"] != "selected" for result in results))


if __name__ == "__main__":
    sys.exit(main())

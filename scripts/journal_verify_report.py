#!/usr/bin/env python3
"""Summarize already captured journalctl --verify output; never modify logs."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import sys
from typing import Iterable


TRUNCATED = re.compile(r"^Journal file .+ is truncated, ignoring file\.?$")


@dataclass(frozen=True)
class Summary:
    passed: int = 0
    failed: int = 0
    ignored_truncated: int = 0

    @property
    def status(self) -> str:
        if self.failed or self.ignored_truncated:
            return "needs_attention"
        if self.passed:
            return "no_issues_reported"
        return "inconclusive"

    @property
    def exit_code(self) -> int:
        return {
            "no_issues_reported": 0,
            "needs_attention": 1,
            "inconclusive": 2,
        }[self.status]

    def as_dict(self) -> dict:
        return {**asdict(self), "status": self.status}


def summarize(lines: Iterable[str]) -> Summary:
    passed = failed = ignored = 0
    for raw in lines:
        line = raw.strip()
        if line.startswith("PASS:") and line[5:].strip():
            passed += 1
        elif line.startswith("FAIL:") and line[5:].strip():
            failed += 1
        elif TRUNCATED.fullmatch(line):
            ignored += 1
    return Summary(passed, failed, ignored)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default="-", help="Text file or '-' for standard input")
    parser.add_argument("--json", action="store_true", help="Produce JSON output")
    args = parser.parse_args(argv)

    try:
        if args.input == "-":
            result = summarize(sys.stdin)
        else:
            with Path(args.input).open("r", encoding="utf-8", errors="replace") as handle:
                result = summarize(handle)
    except OSError:
        print("Could not read verification input.", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.as_dict()))
    else:
        for key, value in result.as_dict().items():
            print(f"{key}: {value}")
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Create and verify a SHA-256 manifest of explicitly selected lab files."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Iterable


HEX_SHA256 = re.compile(r"[0-9a-f]{64}")


def resolve_lab_file(root: Path, relative: str) -> Path:
    """Reject absolute paths, traversal, folders and symlink escapes."""
    rel = Path(relative)
    if rel.is_absolute() or not relative or ".." in rel.parts:
        raise ValueError("Expected a relative file path inside the lab directory.")
    base = root.resolve(strict=True)
    if not base.is_dir():
        raise ValueError("Lab root must be a directory.")
    candidate = (base / rel).resolve(strict=True)
    if not candidate.is_relative_to(base) or not candidate.is_file():
        raise ValueError("Expected a regular file within the lab directory.")
    return candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def baseline(root: Path, files: Iterable[str]) -> dict:
    entries = {}
    for relative in files:
        path = resolve_lab_file(root, relative)
        key = Path(relative).as_posix()
        if key in entries:
            raise ValueError("Duplicate file in manifest.")
        entries[key] = sha256_file(path)
    if not entries:
        raise ValueError("Select at least one file.")
    return {"version": 1, "algorithm": "sha256", "files": entries}


def verify(root: Path, manifest: dict) -> dict:
    if not isinstance(manifest, dict) or manifest.get("version") != 1 or manifest.get("algorithm") != "sha256":
        raise ValueError("Unsupported manifest format.")
    entries = manifest.get("files")
    if not isinstance(entries, dict) or not entries:
        raise ValueError("The manifest has no files.")
    for relative, expected in entries.items():
        if not isinstance(relative, str) or not isinstance(expected, str) or not HEX_SHA256.fullmatch(expected):
            raise ValueError("Invalid manifest entry.")

    results = {}
    for relative, expected in entries.items():
        try:
            path = resolve_lab_file(root, relative)
            results[relative] = "ok" if sha256_file(path) == expected else "changed"
        except FileNotFoundError:
            results[relative] = "missing"
        except (OSError, ValueError, RuntimeError):
            results[relative] = "invalid_or_unreadable"
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="Authorized lab directory")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("baseline", help="Print a manifest for selected files")
    create.add_argument("files", nargs="+", help="File paths relative to the lab directory")
    check = commands.add_parser("verify", help="Check a saved manifest")
    check.add_argument("manifest", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "baseline":
            print(json.dumps(baseline(args.root, args.files), indent=2, sort_keys=True))
            return 0
        with args.manifest.open(encoding="utf-8") as handle:
            manifest = json.load(handle)
        results = verify(args.root, manifest)
        print(json.dumps(results, indent=2, sort_keys=True))
        return 0 if all(status == "ok" for status in results.values()) else 1
    except (OSError, ValueError, RuntimeError):
        print("Invalid or unreadable lab input or manifest.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

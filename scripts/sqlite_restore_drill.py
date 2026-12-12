"""Run isolated SQLite backup and restore scenarios with fictional transaction IDs."""

import argparse
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory


METHODS = ("online", "main-file-only", "truncated-online")
MAX_TRANSACTIONS = 50
MAX_CASES = 12
WAL_HEADER_BYTES = 32


@dataclass(frozen=True)
class Scenario:
    name: str
    method: str
    snapshot_through: int


@dataclass(frozen=True)
class Plan:
    required_through: int
    source_final_through: int
    scenarios: tuple[Scenario, ...]


def read_plan(path: Path) -> Plan:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or set(document) != {
        "required_through", "source_final_through", "scenarios"
    }:
        raise ValueError("plan requires required_through, source_final_through and scenarios")
    final = document["source_final_through"]
    required = document["required_through"]
    if type(final) is not int or not 1 <= final <= MAX_TRANSACTIONS:
        raise ValueError(f"source_final_through must be an integer from 1 to {MAX_TRANSACTIONS}")
    if type(required) is not int or not 1 <= required <= final:
        raise ValueError("required_through must be an integer from 1 to source_final_through")
    entries = document["scenarios"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_CASES:
        raise ValueError(f"scenarios must contain between 1 and {MAX_CASES} entries")

    scenarios = []
    names = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or set(entry) != {"name", "method", "snapshot_through"}:
            raise ValueError(f"scenario {index} requires name, method and snapshot_through")
        name, method, snapshot = entry["name"], entry["method"], entry["snapshot_through"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name):
            raise ValueError(f"scenario {index} needs a lowercase label of up to 40 characters")
        if name in names:
            raise ValueError(f"scenario {index} uses a duplicate label")
        if method not in METHODS:
            raise ValueError(f"scenario {index} method must be one of {', '.join(METHODS)}")
        if type(snapshot) is not int or not 1 <= snapshot <= final:
            raise ValueError(f"scenario {index} snapshot_through must be between 1 and source_final_through")
        names.add(name)
        scenarios.append(Scenario(name, method, snapshot))
    return Plan(required, final, tuple(scenarios))


def read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def copy_with_backup_api(source: Path, target: Path) -> None:
    if target.exists():
        raise FileExistsError("the backup or restore destination already exists")
    with closing(read_only(source)) as reader, closing(sqlite3.connect(target)) as writer:
        reader.backup(writer)


def append_transactions(db: sqlite3.Connection, first: int, last: int) -> None:
    with db:
        db.executemany(
            "INSERT INTO store_transactions (transaction_id) VALUES (?)",
            ((value,) for value in range(first, last + 1)),
        )


def latest_transaction(db: sqlite3.Connection) -> int:
    return db.execute("SELECT MAX(transaction_id) FROM store_transactions").fetchone()[0]


def check_restored_database(restored: Path, required_through: int) -> dict:
    with closing(read_only(restored)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            return {
                "status": "integrity_failed",
                "integrity_check": "failed",
                "restored_count": None,
                "restored_through": None,
            }
        ids = [row[0] for row in db.execute(
            "SELECT transaction_id FROM store_transactions ORDER BY transaction_id"
        )]
    latest = ids[-1] if ids else 0
    if ids != list(range(1, len(ids) + 1)):
        status = "records_inconsistent"
    elif latest < required_through:
        status = "behind_required_checkpoint"
    else:
        status = "verified"
    return {
        "status": status,
        "integrity_check": "ok",
        "restored_count": len(ids),
        "restored_through": latest,
    }


def run_scenario(plan: Plan, case: Scenario) -> dict:
    with TemporaryDirectory(prefix="sqlite-restore-lab-") as temporary:
        work = Path(temporary)
        source, backup, restored = (work / name for name in ("source.db", "backup.db", "restored.db"))
        with closing(sqlite3.connect(source)) as db:
            mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode != "wal":
                raise RuntimeError("the temporary database could not enable WAL")
            # Keep later commits in the WAL until the snapshot has been taken.
            db.execute("PRAGMA wal_autocheckpoint=0")
            db.execute("CREATE TABLE store_transactions (transaction_id INTEGER PRIMARY KEY)")
            append_transactions(db, 1, 1)
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
                raise RuntimeError("the temporary database could not checkpoint its starting record")
            append_transactions(db, 2, case.snapshot_through)
            source_at_snapshot = latest_transaction(db)
            wal = source.with_name(source.name + "-wal")
            wal_contains_frames = wal.exists() and wal.stat().st_size > WAL_HEADER_BYTES

            if case.method == "main-file-only":
                shutil.copyfile(source, backup)
            else:
                copy_with_backup_api(source, backup)
            append_transactions(db, case.snapshot_through + 1, plan.source_final_through)

            if case.method == "truncated-online":
                with backup.open("r+b") as file:
                    file.truncate(100)
            try:
                copy_with_backup_api(backup, restored)
            except sqlite3.DatabaseError:
                verification = {
                    "status": "restore_failed",
                    "integrity_check": "not_run",
                    "restored_count": None,
                    "restored_through": None,
                }
            else:
                verification = check_restored_database(restored, plan.required_through)

            return {
                "name": case.name,
                "method": case.method,
                "source_through_at_snapshot": source_at_snapshot,
                "source_wal_contains_frames": wal_contains_frames,
                "source_through_after_restore": latest_transaction(db),
                **verification,
            }


def run_plan(plan: Plan) -> dict:
    results = [run_scenario(plan, case) for case in plan.scenarios]
    verified = sum(case["status"] == "verified" for case in results)
    return {
        "required_through": plan.required_through,
        "counts": {"verified": verified, "needs_review": len(results) - verified},
        "scenarios": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="JSON scenarios with fictional recovery markers")
    args = parser.parse_args(argv)
    try:
        report = run_plan(read_plan(args.plan))
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(report["counts"]["needs_review"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())

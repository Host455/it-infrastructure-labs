# SQLite backup and restore validation

A fictional store needs to recover its transaction ledger through ID **3**. This exercise takes SQLite backups, restores each into a new database, then checks whether the restored ledger meets that target. It demonstrates backup verification for junior system administration, Linux administration, infrastructure support and NOC operations.

## Run the drill

From the repository root, use Python 3.10 or newer with its standard-library `sqlite3` module and a writable local temporary directory. The script generates all databases and transactions inside disposable temporary directories.

```bash
python3 scripts/sqlite_restore_drill.py fixtures/sqlite_restore_scenarios.json
python3 -m unittest discover -s tests -p test_sqlite_restore_drill.py -v
```

| Scenario | Restore result | Last recovered transaction |
| --- | --- | ---: |
| SQLite backup API | Integrity passes and the target is met | 3 |
| Main-file-only copy while the WAL contains commits | Integrity passes and records 2 and 3 are missing | 1 |
| Truncated copy of the API backup | Restoration fails before integrity validation | — |

The [scenario plan](../fixtures/sqlite_restore_scenarios.json) contains fictional labels and transaction markers. The [generated report](../fixtures/sqlite_restore_report.json) also confirms that each source still has transaction 4 after the restore. The script exits **0** when every scenario reaches the target, **1** when any scenario needs review, and **2** for invalid input or a lab setup error. Expect **1** for the mixed sample.

## How the code works

1. [The script](../scripts/sqlite_restore_drill.py) enables SQLite write-ahead logging (WAL), checkpoints transaction 1 into the main database file, and commits the subsequent transactions to the WAL. It keeps the source connection open and disables automatic checkpointing for the controlled demonstration.
2. The `online` method uses `sqlite3.Connection.backup()` with a read-only source connection. The `main-file-only` method copies the main file in the lab to demonstrate the missing-WAL failure mode. The `truncated-online` method deliberately damages a disposable backup before recovery.
3. The script commits transaction 4 to the sample source after the default snapshot. It restores by copying from the selected backup to a fresh database. It runs `PRAGMA integrity_check`, then checks that transaction IDs start at 1, are consecutive, and reach the required marker.

The recovery marker is a simple stand-in for an application owner’s recovery acceptance criteria. Real systems can require time-based recovery objectives, multiple data stores, application-level checks, retention, and protected backup storage. The plan models one small SQLite database and accepts synthetic scenario instructions only. All databases stay local and are removed when the scenario completes. SQLite can keep committed transactions in its WAL until checkpointing. Sources for the SQLite behavior are the [SQLite WAL guide](https://www.sqlite.org/wal.html), [SQLite backup API guide](https://www.sqlite.org/backup.html) and [SQLite integrity check reference](https://www.sqlite.org/pragma.html#pragma_integrity_check).

## 20-minute hands-on task

Use your authorized local Linux lab. Work from the repository root and keep the varied plans and results in a temporary directory.

### 1. Reproduce the default result (5 minutes)

```bash
lab_dir="$(mktemp -d)"
baseline_rc=0
python3 scripts/sqlite_restore_drill.py fixtures/sqlite_restore_scenarios.json \
  > "$lab_dir/baseline.json" || baseline_rc=$?
test "$baseline_rc" -eq 1
cmp fixtures/sqlite_restore_report.json "$lab_dir/baseline.json"
```

`cmp` succeeds silently when both reports match byte for byte.

### 2. Capture a healthy but outdated backup (8 minutes)

Save a one-scenario plan with the backup taken immediately after transaction 2, while the recovery target stays at 3:

```bash
cat > "$lab_dir/early.json" <<'JSON'
{
  "required_through": 3,
  "source_final_through": 4,
  "scenarios": [
    {"name": "online-replay", "method": "online", "snapshot_through": 2}
  ]
}
JSON
early_rc=0
python3 scripts/sqlite_restore_drill.py "$lab_dir/early.json" \
  > "$lab_dir/early-report.json" || early_rc=$?
test "$early_rc" -eq 1
```

### 3. Back up after the required transaction and verify (7 minutes)

```bash
sed 's/"snapshot_through": 2/"snapshot_through": 3/' \
  "$lab_dir/early.json" > "$lab_dir/after-required.json"
python3 scripts/sqlite_restore_drill.py "$lab_dir/after-required.json" \
  > "$lab_dir/after-required-report.json"
test "$?" -eq 0
python3 - "$lab_dir/early-report.json" "$lab_dir/after-required-report.json" <<'PY'
import json
from pathlib import Path
import sys

early, later = [json.loads(Path(path).read_text())["scenarios"][0] for path in sys.argv[1:]]
assert early["status"] == "behind_required_checkpoint"
assert later["status"] == "verified"
assert [result["restored_through"] for result in (early, later)] == [2, 3]
assert all(result["integrity_check"] == "ok" for result in (early, later))
assert all(result["source_through_after_restore"] == 4 for result in (early, later))
print("Recovery checkpoint verified: early=2 (review), later=3 (pass), sources=4")
PY
```

**Observable success.** Both restored databases pass the integrity check. The early backup needs review with exit 1 and the later backup meets the target with exit 0.

**Interview question.** A restore passes `PRAGMA integrity_check`. How would you decide if it meets the recovery requirement?

**Answer.** Restore into an isolated location. Confirm structural integrity, then compare the restored data with the application's required recovery point and expected records. In the lab, a healthy database with only transactions 1 and 2 still misses required transaction 3.

**Add your own evidence.** After an independent run, add `docs/evidence/sqlite-restore-replay.md` with the date, the two observed transaction markers and exit codes, and your explanation of why a healthy snapshot can miss the recovery point. Publish just these synthetic results and your explanation.

## Validation and attribution

AI-assisted code and documentation. On 12 December 2026, a separate Linux validation environment ran the real SQLite drill under Python 3.12.16 and SQLite 3.53.1. All 18 drill tests and all 168 repository tests passed. These results describe the validation run. The hands-on section is for the portfolio owner's own evidence after independently reproducing it.

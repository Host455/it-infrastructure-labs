# SMB share and NTFS access review

A fictional store user can write a file from the server console, then gets Access Denied when writing to the same file over SMB. The lab shows how to identify which permission layer blocks the action. It also catches a contractor who can read the share because two group grants combine to allow access.

## Run the lab

Use Python 3.10 or newer from the repository root. The script takes a synthetic JSON input and writes a report to stdout.

```bash
python3 scripts/smb_access_review.py fixtures/smb_access_synthetic.json
python3 -m unittest discover -s tests -p test_smb_access_review.py -v
```

| Fictional request | Result | Evidence |
| --- | --- | --- |
| Floor staff read over SMB | Allowed as intended | Both layers grant read |
| Floor staff write over SMB | Unexpected deny | Share layer grants read only |
| Floor staff write locally | Allowed as intended | NTFS allows write |
| Ops write over SMB | Unexpected deny | NTFS grants read only |
| Contractor reads over SMB | Unexpected allow | Group grants pass both layers |
| Visitor writes over SMB | Denied as intended | Both layers lack a write grant |

See the [synthetic plan](../fixtures/smb_access_synthetic.json) and [actual generated report](../fixtures/smb_access_report.json). Exit **0** means all requests matched the plan's intended decisions. Exit **1** flags a mismatch, which is expected for the sample. Exit **2** indicates a malformed plan or unreadable file.

## How the review works

The [script](../scripts/smb_access_review.py) represents a user by their alias and an explicit list of group aliases. For each requested action, it finds every matching allow grant within each applicable layer. An SMB request needs a grant at both the share and the NTFS layer. A request directly against the local file checks NTFS in this model. The report names the granting principals, marks each blocking layer, and compares the result against the intended decision. Microsoft describes evaluating both layers to identify the limiting permission. [Microsoft Learn](https://learn.microsoft.com/en-us/troubleshoot/windows-server/windows-security/access-checks-windows-apis-return-incorrect-results)

**Input and limitations.** Each plan declares fictional `g-` group aliases and `u-` user aliases, then supplies allow grants and uniquely named `r-` requests. `read` and `write` represent independent capabilities for one fictional file, rather than Windows access masks or share permission levels. This model assumes already-resolved memberships and successful authentication. A live Windows effective-access check also needs to account for explicit denies, inheritance, owner privileges, the actual access token, and the file or folder involved. The tool works offline on JSON and performs no logins or ACL changes.

## 20-minute hands-on task

Use an authorized lab and run the commands from the repository root. Keep your working copies in a temporary folder.

### 1. Reproduce the access decisions (5 minutes)

```bash
lab_dir="$(mktemp -d)"
base_rc=0
python3 scripts/smb_access_review.py fixtures/smb_access_synthetic.json \
  > "$lab_dir/baseline.json" || base_rc=$?
test "$base_rc" -eq 1
cmp fixtures/smb_access_report.json "$lab_dir/baseline.json"
```

The silent `cmp` confirms an exact match. Find `r-floor-local-write` and `r-floor-smb-write` in the report and notice which layer is checked for each.

### 2. Adjust the three fictional memberships (8 minutes)

```bash
python3 - "$lab_dir/revised.json" <<'PY'
import json
from pathlib import Path
import sys

plan = json.loads(Path("fixtures/smb_access_synthetic.json").read_text())
plan["users"]["u-floor"] = ["g-share-edit", "g-files-edit"]
plan["users"]["u-ops"] = ["g-share-edit", "g-files-edit"]
plan["users"]["u-contractor"] = ["g-files-read"]
Path(sys.argv[1]).write_text(json.dumps(plan, indent=2) + "\n")
PY
python3 scripts/smb_access_review.py "$lab_dir/revised.json" > "$lab_dir/revised-report.json"
test "$?" -eq 0
```

### 3. Verify the changes (7 minutes)

```bash
python3 - "$lab_dir/baseline.json" "$lab_dir/revised-report.json" <<'PY'
import json
from pathlib import Path
import sys

before, after = [json.loads(Path(path).read_text()) for path in sys.argv[1:]]
assert before["counts"] == {"expected": 3, "unexpected_allow": 1, "unexpected_deny": 2}
assert after["counts"] == {"expected": 6, "unexpected_allow": 0, "unexpected_deny": 0}
rows = {case["id"]: case for case in after["requests"]}
assert rows["r-floor-smb-write"]["decision"] == "allow"
assert rows["r-ops-smb-write"]["decision"] == "allow"
assert rows["r-contractor-read"]["decision"] == "deny"
print("Verified: both SMB writes allowed, contractor read denied, all six decisions match.")
PY
```

**Interview question.** A user can write a file from the server console and gets Access Denied via SMB. Where do you start?

**Answer.** Confirm the same identity and file are involved. Inspect the share permission and group membership for the write action, then verify the NTFS permission and the access token used by the remote connection.

**Add your own evidence.** After you run the lab yourself, add `docs/evidence/smb-access-replay.md` with your date, the two mismatch counts before and after, and one sentence about which layer blocked the floor user's remote write. Record the lab's fictional aliases and results only.

## Validation and attribution

AI-assisted code, fixtures and documentation. On 13 December 2026, Python 3.12.16 on Linux ran all 20 new tests and all 188 repository tests. The report was produced by the offline model. The exercise is for independent reproduction. The validation environment used synthetic inputs throughout.

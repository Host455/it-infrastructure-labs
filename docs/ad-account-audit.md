# Active Directory account lifecycle review (read-only learning lab)

[Back to portfolio](../README.md) · [Windows Server and AD reference lab](windows-ad-lab.md)

## Objective

Practice the reasoning an entry-level system administrator uses during an account lifecycle or identity-hygiene review: assess old enabled accounts, inconsistent logon data, upcoming expiration and documented password-policy exceptions. This is an offline Python learning tool for synthetic or intentionally sanitized normalized CSV data; it never contacts Active Directory, modifies an account or authenticates to a domain.

### Why this matters for a junior role

- **Account status versus account expiration:** the Enabled flag and expiration time are separate indicators. An account can be enabled in inventory but already expired; check its lifecycle rather than assuming the user can sign in.
- **Activity evidence:** an AD replicated logon timestamp is updated periodically, so it is approximate. A stale or blank field is a review candidate, not definitive proof that an account was never used.
- **Operational safety:** validate identity ownership, policy and dependency impact before disabling or changing any account. Service and shared-workflow accounts may have legitimate exceptions.

## Repository files

| File | Purpose |
| --- | --- |
| [scripts/ad_account_audit.py](../scripts/ad_account_audit.py) | CSV parsing, validation, review rules, JSON output and command-line interface |
| [fixtures/ad_accounts_synthetic.csv](../fixtures/ad_accounts_synthetic.csv) | Ten entirely fictional lab-account records |
| [fixtures/ad_audit_report.json](../fixtures/ad_audit_report.json) | Actual generated report from the synthetic input |
| [tests/test_ad_account_audit.py](../tests/test_ad_account_audit.py) | Automated boundary, data validation and CLI tests |

Python 3.10+; no third-party packages are required.

## Normalized input contract

The CSV header must match this exact order. All time values must be ISO-8601 timestamps with an explicit timezone, normalized internally to UTC. Optional timestamp fields may be empty.

| Field | Expected value |
| --- | --- |
| account_id | Unique sanitized alias, e.g. `lab-001`; case-insensitive uniqueness |
| account_kind | Declared inventory classification: `human`, `service` or `unknown` (not inferred) |
| enabled | `true` or `false` |
| created_utc | Required account creation timestamp |
| last_logon_utc | Approximate replicated activity timestamp; blank means no data supplied |
| password_never_expires | `true` or `false`; metadata flag, not a policy violation by itself |
| expires_utc | Account expiration timestamp; blank means no expiration supplied in this normalized snapshot |

Never put actual usernames, UPNs, SIDs, DNs, group memberships, raw directory exports, credentials or host identifiers into this public repository. For practice, use the supplied fictional aliases. The alias validator checks syntax, not whether a name is genuinely anonymized.

## Rules and interpretation

The review time is an explicit CLI argument. Defaults (90 days for stale activity; 14 days for upcoming expiry) are illustrative training settings, not universal AD policy. Both boundaries are inclusive; a zero-day expiry window suppresses upcoming-expiry findings. Whole-day metrics in output are floored.

| Rule | Trigger | Analyst interpretation |
| --- | --- | --- |
| stale_activity_review | Enabled account with consistent activity timestamp at least the stale threshold behind audit time | Review approximate logon history, ownership and dependencies |
| missing_logon_evidence | Older enabled account without activity timestamp | Investigate evidence availability; do not assert never used |
| enabled_but_expired | Enabled inventory flag and expiration at or before audit time | Reconcile expiry and lifecycle without assuming sign-in eligibility |
| expiry_due_soon | Enabled account with future expiry within review window | Confirm intended expiration and owner request |
| password_expiry_exception | Enabled account marked password-never-expires | Review the approved exception and policy, especially service accounts |
| future_logon_timestamp / logon_before_creation | Activity after audit time or before creation | Review clock, export source and inconsistency; do not also treat this timestamp as stale |

Disabled accounts are counted without emitting enabled-account policy or lifecycle findings. Timestamp consistency findings still apply. Input with duplicate aliases, missing schema, invalid booleans, naive time, future creation or incorrect parameters is rejected rather than silently discarded.

## Reproduce in 20 minutes

From the repository root, on Windows with Python available or on Linux:

```bash
python -m unittest discover -s tests -p test_ad_account_audit.py -v
python scripts/ad_account_audit.py fixtures/ad_accounts_synthetic.csv --as-of 2026-12-06T00:00:00Z
```

The fixed audit instant makes the synthetic results deterministic. Use `python3` on systems that do not have a `python` alias. The expected status is `needs_review` (exit 1), not a program error:

| Metric | Actual synthetic run |
| --- | ---: |
| Accounts | 10 |
| Enabled / disabled | 9 / 1 |
| Accounts with findings | 7 |
| Review findings | 8 |

Now tune the thresholds and compare the counts:

```bash
python scripts/ad_account_audit.py fixtures/ad_accounts_synthetic.csv --as-of 2026-12-06T00:00:00Z --stale-days 120 --expiry-window-days 7
```

Expected: **5 findings**. Two upcoming expiry reviews and the 90-day boundary account's stale flag disappear. This demonstrates why thresholds change alert volume and how to check that other findings remain.

Exit status: 0 = records processed with no findings; 1 = records need review; 2 = invalid input or no data. A successful empty audit must not be interpreted as evidence of directory health.

### Optional Windows Server read-only inspection (five minutes)

Only if you already have a working, authorized isolated AD lab and the ActiveDirectory PowerShell module installed. Substitute the DN of your **own test OU**; the following name is fictitious. Do not run this against a real employer's directory.

```powershell
Import-Module ActiveDirectory
$LabOU = "OU=Lab,DC=ad,DC=example,DC=test"
Get-ADUser -Filter * -SearchBase $LabOU -SearchScope OneLevel `
    -Properties whenCreated,LastLogonDate,PasswordNeverExpires,AccountExpirationDate |
    Select-Object Enabled,whenCreated,LastLogonDate,PasswordNeverExpires,AccountExpirationDate
```

Compare the displayed fields with the normalized schema. The Python utility uses the supplied, approximate timestamp and does not parse a live PowerShell export automatically. Any local conversion must use UTC-aware values, an explicit account kind or `unknown`, and freshly assigned aliases. Keep real outputs local. This optional command is a reference, not an independently tested Windows execution in this repository.

### Interview rehearsal

**Question:** A user has an enabled flag and its replicated last-logon timestamp is 100 days old. Would you disable the account immediately?

**Answer:** No. The timestamp is approximate and an old value alone is not sufficient. Check the account type, owner, recent authorized activity evidence, expiry state and dependency/approval workflow. Record it as a review item; perform remediation only after authorization.

### Add authentic personal evidence

Run both synthetic commands yourself, preserve only their fictional output, and write a short dated note in your own words comparing 8 versus 5 findings and explaining why the expired account is not necessarily login-capable. You may add a cropped screenshot of your own synthetic terminal output with any local username/path removed after completing the exercise. Do not claim a screenshot or live AD test you have not performed.

## Validation and limitations

- 16 new AD-review unit tests passed on 6 December 2026 in a separate Python validation environment; the existing 13 portfolio utility tests also passed (29 total).
- The example JSON is actual software output from a fictional CSV; the tuned run was independently checked.
- This educational review engine is not a full AD security scanner. It neither calculates effective access, group privilege, policy compliance nor LDAP permissions, nor proves compromise. The replicated AD activity indicator has update limitations; look at additional authoritative directory/log evidence before action.
- AI-assisted code and documentation are prepared for Jils Roy's learning portfolio. Windows/AD PowerShell instructions are references, not a claim of a live AD deployment or Windows lab run. No real directory data was used.

## Official references

- [Microsoft Learn: Get-ADUser](https://learn.microsoft.com/en-us/powershell/module/activedirectory/get-aduser)
- [Microsoft Learn: lastLogonTimestamp attribute and update behavior](https://learn.microsoft.com/en-us/windows/win32/adschema/a-lastlogontimestamp)
- [Microsoft Learn: Search-ADAccount (account inactivity and expiration)](https://learn.microsoft.com/en-us/powershell/module/activedirectory/search-adaccount)

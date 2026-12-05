# Linux journal integrity investigation

[Back to portfolio](../README.md)

**Context:** Personal Kali Linux lab, 2 December 2026. The objective was to verify the integrity of systemd journal files and understand unusual results.

## Actual observation (sanitized)

Command recorded in the lab:

```bash
sudo journalctl --verify
```

The saved output contained 90 PASS records, 2 FAIL records reporting journal corruption, and 1 truncated journal file that the tool ignored. The failing records included an invalid hash/object and data missing from a hash table. Machine identifiers, journal identifiers and raw file paths have been omitted.

| Observed result | Count | Meaning |
| --- | ---: | --- |
| PASS | 90 | Verification reported a pass for the file |
| FAIL | 2 | Structural integrity verification failed |
| Truncated and ignored | 1 | The file was not fully verified |

This is a count of the reported records, not a guarantee that all historical logs remain available or that the host is secure. A corrupted journal is not by itself proof of intrusion. Unexpected shutdown, storage/filesystem problems or other causes may contribute; the original lab output alone does not identify a root cause.

## Safe next checks

These are proposed follow-up checks, not claims of completed tests:

```bash
sudo journalctl --disk-usage
df -h /var/log
df -i /var/log
lsblk
sudo journalctl -k -p warning --since "7 days ago"
sudo journalctl -u systemd-journald --since "7 days ago"
```

Review recent shutdown, kernel and storage events; compare with any independent logs or snapshots. For a real incident, preserve the affected files and relevant timestamps according to the organization's evidence-handling process before repair, rotation, deletion, or service restarts. Structural verification is not cryptographic proof of authenticity unless an appropriate sealing/verification scheme has also been configured.

## Reproducible report utility

The companion Python script summarizes verification records without reproducing machine IDs or file contents. It reads already captured text and does not access or modify the journal itself.

```bash
python scripts/journal_verify_report.py fixtures/journal_verify_sample.txt --json
```

Expected values for this deliberately reduced, **synthetic** fixture:

```json
{"passed": 3, "failed": 2, "ignored_truncated": 1, "status": "needs_attention"}
```

Exit codes:

- 0 — at least one PASS and no recognized failures or truncated-file notices.
- 1 — at least one recognized failure or truncated-file notice.
- 2 — no recognized records, invalid arguments, or an unreadable input.

The parser is intentionally not a full journal verifier and cannot establish authenticity or recover files. It only summarizes the recognized records. Inspect the real command status and all diagnostics separately.

## What this demonstrates

Linux CLI, journalctl, interpreting log integrity failures, distinguishing evidence from assumptions, operational triage, and defensive Python text processing.

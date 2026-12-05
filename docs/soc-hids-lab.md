# Splunk SIEM & host-based intrusion detection

[Back to portfolio](../README.md)

## Academic project and lab work

My B.Sc. Cyber Forensics academic project (November 2024–May 2025) explored host-based intrusion detection using system log analysis and file integrity monitoring. It combined suspicious-event identification with cryptographic hashing to detect unauthorized modifications. My Splunk learning labs covered log ingestion, SPL searching and analysis of DNS, DHCP and HTTP activity.

The original academic application is kept private. This public case study uses separate, small, synthetic examples and does not copy the original source, database, logs or secrets.

## Conceptual workflow

```text
Authorized host logs --> parser / rule checks --> security events --> analyst triage
Lab files -----------> SHA-256 baseline ------> comparison ------> changed-file report
```

A detection is a signal for investigation, not proof of compromise. Compare events with context, expected activity, asset criticality and other evidence. A hash difference shows changed content, but does not identify who changed it or whether the change was malicious.

## Splunk practice with synthetic data

The [network event fixture](../fixtures/network_events.csv) contains fictional entries using documentation-only IP addresses. In a personal Splunk lab, import it as CSV into a test index such as `infra_lab` and assign a sourcetype such as `infra_lab_csv`. Confirm extraction of the CSV fields and choose a time range that includes all fixture rows.

```spl
index=infra_lab sourcetype=infra_lab_csv
| stats count by event_type action
```

```spl
index=infra_lab sourcetype=infra_lab_csv event_type=auth action=failure
| stats count as failed_attempts by src_ip user
| where failed_attempts >= 3
```

Expected for the synthetic fixture: `192.0.2.10` / `lab-user` has 3 failed login events. This simple threshold is a learning example; production detections require a time window, appropriate baselines and additional context.

```spl
index=infra_lab sourcetype=infra_lab_csv event_type=dns
| stats count by resource status
```

Other exercises: filter HTTP 4xx events and review the DHCP event sequence. The queries and expected counts are reproducible reference exercises; this repository does not claim that a new Splunk deployment or query execution has been verified.

## Local file integrity demonstration

The standalone [file integrity helper](../scripts/file_integrity.py) creates a SHA-256 manifest of explicitly selected files under a lab directory and checks it later. It is a new learning utility, not the original Django/HIDS application.

From the repository root on Linux or macOS:

```bash
workdir="$(mktemp -d)"
cp fixtures/integrity-demo.txt "$workdir/demo.txt"
python scripts/file_integrity.py --root "$workdir" baseline demo.txt > "$workdir/manifest.json"
python scripts/file_integrity.py --root "$workdir" verify "$workdir/manifest.json"
printf '\nAuthorized test change\n' >> "$workdir/demo.txt"
python scripts/file_integrity.py --root "$workdir" verify "$workdir/manifest.json"
```

The first verification should report `ok` and exit 0; the second should report `changed` and exit 1. Keep the trusted baseline independently protected; any attacker who can replace both the baseline and the file can defeat this simple check. There is no real-time monitoring or incident attribution.

## Skills supported

SIEM fundamentals, SPL, security event triage, log analysis, file hashing, Python, test design and evidence handling.

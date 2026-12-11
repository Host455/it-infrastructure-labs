# TLS certificate trust, identity and renewal triage

**Scope:** a local, read-only OpenSSL learning exercise using fictional public X.509
certificates. AI-assisted implementation, fixture generation and automated
validation in a separate Linux environment; not an enterprise deployment or
a claim that the portfolio owner independently completed the exercise.

## Why this matters

A browser or API client can reject a TLS endpoint even while the application
is running and its certificate has not expired. A help-desk, NOC or system
administrator needs to distinguish:

- **Trust/path building:** the server certificate (leaf) must lead through
  any intermediate issuer certificates to a trusted root. Sending a root
  certificate does not make that root trusted by a client.
- **Identity:** the expected DNS name must match an identity on the certificate,
  normally a DNS Subject Alternative Name (SAN).
- **Purpose:** the certificate and chain must be suitable for TLS server
  authentication, not merely signed and unexpired. A client-authentication-only
  certificate is not appropriate for a TLS server.
- **Time:** the validation time must be within the certificate validity
  interval; accurate system time matters. A planned renewal warning is
  different from an already expired certificate.

```mermaid
flowchart TD
    A[Expected TLS server name] --> B[Leaf certificate: web.lab.test]
    B -->|Signed by| C[Fictional issuing CA]
    C -->|Signed by| D[Fictional root CA]
    E[Explicit trusted CA bundle] --> D
    F[Evaluation time] --> B
    F --> C
    F --> D
```

The implementation starts with **public certificate files**; no TLS connection
or remote host is involved. It performs actual cryptographic path and hostname
verification with OpenSSL, rather than pretending that a synthetic string
comparison establishes certificate trust.

## Files

| Path | Purpose |
| --- | --- |
| [scripts/tls_cert_audit.py](../scripts/tls_cert_audit.py) | Read-only checker with a deterministic demo and JSON output |
| [fixtures/tls_certificates/root.pem](../fixtures/tls_certificates/root.pem) | Fictional root trust anchor |
| [fixtures/tls_certificates/issuing.pem](../fixtures/tls_certificates/issuing.pem) | Fictional issuing/intermediate CA |
| [fixtures/tls_certificates/server.pem](../fixtures/tls_certificates/server.pem) | Fictional serverAuth leaf with DNS SAN `web.lab.test` |
| [fixtures/tls_certificates/client-only.pem](../fixtures/tls_certificates/client-only.pem) | Purpose-mismatch leaf with clientAuth only |
| [fixtures/tls_certificate_demo_report.json](../fixtures/tls_certificate_demo_report.json) | Actual JSON from the seven-case demo |
| [tests/test_tls_cert_audit.py](../tests/test_tls_cert_audit.py) | Input validation, OpenSSL integration and CLI regression tests |

Requirements: Python 3.10+ and the **OpenSSL 3.x or newer CLI** on PATH.
No third-party Python packages, administrator privileges, network access or
system trust-store changes are needed. The checked-in certificates allow the
exercise to run without keys or a certificate generator.

## Run the demo

From the repository root on Linux or WSL:

```bash
python3 --version
openssl version
python3 scripts/tls_cert_audit.py demo
python3 -m unittest discover -s tests -p 'test_tls_cert_audit.py' -v
```

The demo evaluates the same public certificate bytes at fixed timestamps.
It exits 0 when all expected outcomes match, even though some individual
scenarios intentionally fail verification. The generated report contains
`"all_expected": true`. To check reproducibility:

```bash
report=$(mktemp)
python3 scripts/tls_cert_audit.py demo > "$report"
diff -u fixtures/tls_certificate_demo_report.json "$report"
rm -- "$report"
```

No output from `diff` means the report matched. A real certificate check, not
the demo harness, uses exit 1 for a review-worthy finding.

## What the code does

1. Validates a whole-second, timezone-aware `--as-of` timestamp (or defaults to
   current UTC), an ASCII DNS hostname, and a configurable leaf-renewal window.
2. Reads bounded **certificate-only** PEM input: exactly one leaf and up to
   16 public certificates in each trust or intermediate bundle (256 KiB per
   input). It rejects non-certificate PEM blocks, malformed certificates,
   empty bundles and non-regular files. Private keys are neither needed nor
   accepted.
3. Uses `openssl x509 -noout -dates` to parse actual validity dates. It reports
   time remaining in seconds and marks the leaf as `valid`, `renewal_due`,
   `not_yet_valid` or `expired`. The renewal boundary is inclusive. In the
   tested OpenSSL version, verification rejects the leaf at the exact
   `notAfter` instant; the script uses the same boundary. The warning threshold
   is 30 days by default; 0 disables proactive warnings, not expiration checks.
4. Copies only the validated **public** certificate bytes into a temporary
   directory and runs OpenSSL with subprocess argument lists (no shell).
   `-CAfile` points at the explicit trust bundle, `-untrusted` supplies any
   intermediate bundle, and `-no-CApath -no-CAstore` prevent fallback to the
   default CA directory/store. `-purpose sslserver` checks server suitability
   and `-attime` uses the evaluation timestamp.
5. If chain/purpose verification passes, repeats verification with
   `-verify_hostname`. If the chain failed, hostname verification is
   `not_checked` rather than falsely labeled a name mismatch.
6. Reports the three independent inspection stages, selected OpenSSL error
   codes/depths, and an overall pass/review result. It does not dump raw
   OpenSSL output, local file paths, certificate subjects, or environment
   variables. The requested DNS name is included, so only publish sanitized
   results from the fictional fixture.

A check uses real OpenSSL verification. It returns:

| Check exit code | Meaning |
| --- | --- |
| 0 | Leaf outside the renewal-review window; chain/purpose and hostname verified |
| 1 | Review needed, including an upcoming renewal or failed verification |
| 2 | Invalid input, unavailable/incompatible OpenSSL, or inability to complete verification |

An input/tool failure is not the same as a measured certificate verification
failure.

### Verified result matrix

The demo includes the following seven scenarios. All were generated from
actual OpenSSL calls with the committed public fixture certificates.

| Case | Leaf time | Chain / server purpose | DNS hostname | OpenSSL error | Check result |
| --- | --- | --- | --- | --- | --- |
| Healthy | Valid, 52 days remaining | Pass | Pass | — | Pass |
| Missing intermediate | Valid | Fail | Not checked | 20 (local issuer missing) | Review |
| Wrong hostname | Valid | Pass | Fail | 62 (hostname mismatch) | Review |
| Renewal window | Exactly 30 days remaining | Pass | Pass | — | Review |
| Expired at notAfter | Expired | Fail | Not checked | 10 (expired) | Review |
| Before notBefore | Not yet valid | Fail | Not checked | 9 (not yet valid) | Review |
| Client-only leaf | Valid | Fail | Not checked | 26 (unsuitable purpose) | Review |

Treat error numbers as diagnostic evidence, not as proof of why a production
deployment is broken. For example, an issuer error can indicate a missing
intermediate, an incorrect bundle, or a mismatched issuer—not just a single
cause. In the fictional scenario we deliberately remove the intermediate.

## Hands-on exercise — approximately 20 minutes

Use only the bundled fictional certificate files. This is safe to perform in a
local Kali/Linux VM without contacting any servers. Open a terminal in the
repository root; do not use `sudo` or install these certificates in your system
trust store.

### 1. Inspect the certificate (0–4 min)

```bash
f=fixtures/tls_certificates
openssl x509 -in "$f/server.pem" -noout -subject -issuer -dates \
    -ext subjectAltName,extendedKeyUsage
openssl x509 -in "$f/issuing.pem" -noout -subject -issuer
openssl x509 -in "$f/root.pem" -noout -subject -issuer
```

**Success check:** the leaf SAN contains `DNS:web.lab.test`, the issuer is the
fictional issuing CA, and its EKU says TLS Web Server Authentication.
The issuing CA is signed by the fictional root; the root is self-issued.

### 2. Verify the healthy path, then remove the intermediate (4–10 min)

Define a small shell helper that is valid only in the current terminal session:

```bash
audit_lab() {
    python3 scripts/tls_cert_audit.py check \
        --cert "$f/server.pem" --ca "$f/root.pem" "$@"
}
audit_lab --chain "$f/issuing.pem" --hostname web.lab.test \
    --as-of 2026-12-11T00:00:00Z
echo "exit=$?"

audit_lab --hostname web.lab.test --as-of 2026-12-11T00:00:00Z
echo "exit=$?"
```

The first command should exit 0 with `result: pass`; the second deliberately
omits the intermediate and exits 1 with error 20 and hostname `not_checked`.
**Restore** the `--chain "$f/issuing.pem"` argument to resolve the simulated
issuer issue. No actual certificate or service was modified.

### 3. Simulate an incorrect DNS name (10–14 min)

```bash
audit_lab --chain "$f/issuing.pem" --hostname other.lab.test \
    --as-of 2026-12-11T00:00:00Z
echo "exit=$?"
```

**Success check:** chain/purpose is `pass`, hostname is `fail`, error 62 and
exit 1. The leaf's dates have not changed. A verified chain is not sufficient
without validation of the requested service identity.

### 4. Simulate renewal and expiry without changing the system clock (14–18 min)

```bash
audit_lab --chain "$f/issuing.pem" --hostname web.lab.test \
    --as-of 2027-01-02T00:00:00Z
echo "exit=$?"

audit_lab --chain "$f/issuing.pem" --hostname web.lab.test \
    --as-of 2027-02-01T00:00:00Z
echo "exit=$?"
```

**Success check:** the first is a proactive renewal warning (exactly 30 days
remaining), but still verifies the chain and name. The second expires at
`notAfter` with error 10. Both checks exit 1 for different reasons.

### 5. Complete the demonstration and record evidence (18–20 min)

```bash
python3 scripts/tls_cert_audit.py demo
python3 -m unittest discover -s tests -p 'test_tls_cert_audit.py' -q
```

**Success check:** all seven scenarios match their expected outputs and the
31 new tests pass when OpenSSL 3 is installed. The script never changes the
system clock, certificate store or any live service.

**Personal evidence next step:** independently execute the five `audit_lab`
checks above. Create a short local Markdown note under the already ignored
`artifacts/` directory listing your date, OpenSSL major version, the five
observed exit codes, and one sentence about how supplying the intermediate
fixes the path. After checking that it contains only the fictional names and
no real addresses, logs, paths, keys or contact information, add the note as
`docs/evidence/tls-certificate-lab.md` to demonstrate your own completion.
Do not claim this until you actually execute it.

## Troubleshooting and interview perspective

When authorized to troubleshoot a real endpoint, first identify which client
fails, confirm the correct time and requesting DNS name, and examine the
certificate and intermediate chain actually served by that endpoint. Use the
organization's approved trust anchors. If the leaf is expiring, plan renewal
and deployment before the expiry; if a SAN mismatch occurs, verify the service
name and certificate/SNI selection before replacing the certificate. Escalate
revocation, certificate compromise, or trust-store change decisions according
to the organization's procedures. Do not turn off verification to make an
error disappear.

**Interview question:** An HTTPS certificate is not expired, but users still
receive a certificate warning. Why, and what would you check first?

**Answer:** Date validity is only one requirement. The client must build a
valid certificate path to a trusted CA, the certificate must be suitable for
server authentication, and the requested DNS name must match its identity
(normally SAN). I would confirm client time and the requested name, check the
actual served leaf and intermediates against approved trust, and inspect the
failure category. I would fix the missing chain or incorrect certificate
rather than disabling TLS verification or trusting an unknown certificate.

## Fixture provenance, safety and limitations

Fixture certificates were generated with OpenSSL 3.5.10 using fresh disposable
2048-bit RSA keys and SHA-256 signatures, the following fixed validity intervals,
and simple X.509 v3 extensions. The reserved `.test` namespace and generic
fictional CA names are deliberate. Private keys and signing requests were
created only in an isolated temporary directory and discarded. The repository
contains only the four public certificates; no service can be deployed with
these public files alone.

| Certificate | Serial (hex) | Not before UTC | Not after UTC | Extensions |
| --- | --- | --- | --- | --- |
| Root | 1001 | 2025-01-01 | 2035-01-01 | CA true, pathlen 1, keyCertSign/cRLSign |
| Issuing | 1002 | 2025-06-01 | 2030-01-01 | CA true, pathlen 0, keyCertSign/cRLSign |
| Server | 1003 | 2026-12-01 | 2027-02-01 | CA false, serverAuth, DNS:web.lab.test |
| Client only | 1004 | 2026-12-01 | 2027-02-01 | CA false, clientAuth, DNS:web.lab.test |

The committed fixture is deterministic for verification. A new generation of
random keypairs would produce different certificate bytes; the same extensions,
relationships and times should produce equivalent results. Never add these
fictional anchors to operating-system or browser trust stores. Keep any
independently generated lab private keys outside a Git repository.

Limitations:

- This is **offline**, not an HTTPS connection test. It cannot observe which
  certificate a real endpoint actually serves, SNI selection, TLS negotiation,
  ciphers, listening ports, packet loss or whether a service possesses the key.
- It uses OpenSSL's DNS verification rules (including legacy subject CN
  fallback when applicable); it is not a SAN-only or browser-compatibility
  check. Expected hostnames are ASCII DNS names only; URLs, IP names, and
  wildcard inputs are rejected. IDNs must be supplied as ASCII A-labels.
- The operator chooses the explicit trust bundle; successful verification
  does not establish whether that bundle is organizationally approved.
  Revocation (CRL/OCSP), pinning, trust-anchor distribution, certificate
  lifecycle management, and application-specific TLS policy are not implemented.
- The renewal window covers the leaf only. OpenSSL also checks issuer validity
  at the evaluation time; the tool does not schedule renewal of intermediates
  or root certificates.
- The implementation was validated on Linux with Python 3.12.16 and OpenSSL
  3.5.10. Integration tests will skip if a compatible OpenSSL is unavailable;
  the checker then exits 2. Reproducing the lab is not proof of professional PKI
  operation or formal vendor certification.

## Executed validation

On 11 December 2026, the seven-case demo was run against the actual public
certificate fixtures, and the checked-in JSON report was generated from that
run. All **31 new tests** and all **150 repository tests** passed in a separate
Linux validation environment (Python 3.12.16, OpenSSL 3.5.10). The tests cover
path building, hostname mismatch, time boundaries, server purpose, explicit
trust, PEM input validation, CLI exit codes and deterministic report
reproduction. No production systems or private project materials were used.

# HTTP liveness and readiness troubleshooting

[Back to portfolio](../README.md)

**Focus:** Linux/IT support, NOC first-response diagnostics, HTTP application health and Docker healthchecks.

## Why this lab exists

A server can have a running process and an open TCP port while still being unable to handle useful requests. A liveness endpoint answers whether the demo process can respond. A readiness endpoint answers whether the demo has its simulated dependency available. Neither automatically establishes end-to-end availability for a real client.

This lab provides a small HTTP demo service and a matching Python probe, intended only for the demo listener. It does not scan a network, restart existing services or inspect containers' environments. The server and probe use `127.0.0.1` exclusively; point the probe only at your own chosen demo port, not an existing application. A temporary, empty marker file represents a dependency becoming ready; it is **not** a real database or production dependency.

## Run the demonstrated case

From this repository's root, with Python 3.10 or newer (standard library only):

```bash
python3 scripts/service_health_lab.py demo
python3 -m unittest discover -s tests -p 'test_service_health_lab.py' -v
```

The `demo` command starts an actual HTTP listener on an OS-assigned loopback port, calls it over TCP, creates its own readiness marker in a temporary directory, repeats the checks, and cleans up the listener and directory. It prints deterministic JSON without host identifiers, timestamps, paths, response bodies or environment values.

The [generated demo report](../fixtures/service_health_demo_report.json) records these **observed synthetic-lab results**:

| State | `/live` | `/ready` | Combined result | `check` exit |
| --- | --- | --- | --- | ---: |
| Dependency not ready | HTTP 200 | HTTP 503 | `live_not_ready` | 1 |
| Dependency ready | HTTP 200 | HTTP 200 | `checks_passed` | 0 |

The `demo` command itself exits 0 when the *expected before/after transition* occurs, even though the first check deliberately fails. Otherwise it exits 1. Compare the reproducible output without overwriting the tracked fixture:

```bash
python3 scripts/service_health_lab.py demo | diff -u fixtures/service_health_demo_report.json -
```

## Read the code

| Function | Responsibility |
| --- | --- |
| `make_server()` | Serve two fixed HTTP endpoints on IPv4 loopback. `/ready` is 503 while the optional marker file is absent; `/live` still responds. |
| `probe()` | Send one GET request to the selected endpoint. Interpret the HTTP status and exact expected body. Distinguish transport and protocol errors. |
| `check_health()` | Combine the selected observations into a small structured result. A passing liveness-only check does not imply readiness. |
| `demo()` | Create a disposable case, observe both states through real HTTP requests and clean up. |
| `main()` | Validate CLI inputs, produce JSON and return a useful process exit status. |

The probe intentionally accepts only the demo's `/live` and `/ready` responses, not arbitrary websites. It checks one user-selected port, does not follow redirects or use configured HTTP proxies, and bounds response-body reads. A connection error is only an observation; it is not an automatic root-cause diagnosis.

### Signals and return codes

| Signal | Interpretation / follow-up |
| --- | --- |
| `connection_refused` | The connection was rejected. On the relevant host/port, check the listener, bind address, service status and any explicit reject rule. |
| `timeout` | A socket operation exceeded the timeout. Check path and application responsiveness; do not assume a firewall is the cause. |
| `protocol_error` | The response was not valid HTTP for this client. Check whether this is the correct protocol and service. |
| `connection_error` | Another transport failure occurred. Inspect authorized client/server diagnostics locally. |
| `http_error` | An HTTP status outside the demo's expected contract was received, such as 404 or 500. Inspect the application route and dependencies. |
| `unexpected_response` | Status alone was not enough: the body or length did not match the known demo contract. Check the target/port and other local services. |
| `not_ready` | The known readiness endpoint returned its expected 503 response. In this lab, the marker is missing. A real application might be waiting on a dependency or initialization. |
| `ok` | The selected endpoint returned its known HTTP 200 response. This is not proof of wider service availability or security. |

`check` exits **0** if all selected checks pass, **1** if any check needs attention, and **2** for invalid CLI arguments. Setup errors in `serve` or `demo` also use exit 2. The timeout is per socket operation (default 2 seconds), not a strict end-to-end deadline. Each check is a single snapshot, not a continuously running monitor.

## 20-minute personal lab

**Prerequisites:** an authorized Linux VM, Python 3.10+, two terminal windows, and a local port you choose for this demo. Use a clean clone or an up-to-date copy without overwriting your own work. The commands assume Bash and run from the repository root.

### 1. Reproduce the automatic case (4 minutes)

```bash
python3 scripts/service_health_lab.py demo
python3 -m unittest discover -s tests -p 'test_service_health_lab.py' -v
```

Success: the report ends with `"expected_transition": true` and the focused test suite passes. Read `probe()` and `check_health()` before the next step.

### 2. Observe a listening but unready service (6 minutes)

First make sure the chosen demo port is unused. If the command shows an existing listener, choose a different unused port and substitute it in all following commands. Do not stop or probe someone else's service.

**Terminal A:**

```bash
ss -ltn 'sport = :18080'
lab_dir="$(mktemp -d)"
printf 'Local marker path: %s/ready\n' "$lab_dir"
python3 scripts/service_health_lab.py serve --port 18080 --ready-file "$lab_dir/ready"
```

Keep that terminal running. If the listener fails to start, do not run the checks against that port.

**Terminal B** (same repository directory):

```bash
ss -ltn 'sport = :18080'
python3 scripts/service_health_lab.py check --port 18080 --endpoint live
echo "liveness exit: $?"
python3 scripts/service_health_lab.py check --port 18080
echo "combined exit: $?"
```

Observe a loopback listener, liveness exit 0, and combined exit 1 (`live_not_ready` with readiness HTTP 503). An established listener and successful liveness check did not prove readiness.

### 3. Simulate dependency recovery, then retest (5 minutes)

In Terminal B, copy the **exact disposable marker path printed by Terminal A**, not a real application or configuration path:

```bash
read -r -p 'Paste the demo marker path: ' marker
touch -- "$marker"
python3 scripts/service_health_lab.py check --port 18080
echo "combined exit: $?"
```

Expected: both HTTP statuses are 200, the combined status is `checks_passed`, and exit is 0. No service restart occurred. Return to Terminal A and press Ctrl-C to stop **only your own foreground demo**. Then clean up the empty marker and temporary directory:

```bash
rm -f -- "$lab_dir/ready"
rmdir -- "$lab_dir"
```

If the port is no longer listening and nobody else has started a service on it, run the check one last time in Terminal B. Expected result is `connection_refused` and exit 1. Unlike a 503, this has no HTTP response. Do not kill arbitrary PIDs or restart existing containers to force the result.

### 4. Explain the result and capture your own evidence (5 minutes)

Write a sanitized incident note using only the states, HTTP codes, exit codes and your explanation. Explain why a successful TCP connection is insufficient, why the marker changed only readiness, and what you would inspect for a real missing dependency. Include your actual run date and whether you independently completed the exercise.

**Interview question:** A container is running, its HTTP liveness check is 200, but readiness is 503. Should you immediately restart it?

**Answer:** No. First distinguish process status from dependency/application readiness, confirm impact and inspect approved application and dependency diagnostics. Verify the cause, follow change approval or escalation procedures, and retest readiness after an approved correction. A restart is not automatically a solution.

## Optional Docker extension (another 5–10 minutes)

This is a reference procedure for an authorized Docker VM; **the Docker engine was not available in the validation environment**, so these container commands were not executed there. The same service/probe logic has been exercised with real local HTTP traffic outside Docker. Docker's health status is additional to the container's process status; an unsuccessful healthcheck can result in an unhealthy running container. The healthcheck interval, retry count and timeout control the detection behavior.

Use an already available, approved `python:3.12-slim` image. If the image check fails, skip this extension until an approved image is available; do not pull or modify existing workloads just for this exercise. The container below has no external network interface or published ports and mounts only the reviewed demo script as read-only. It uses a disposable `/tmp` for its marker.

```bash
docker image inspect python:3.12-slim --format '{{.Id}}' >/dev/null
lab_name="service-health-lab-$(date +%s)-$$"
docker run --rm -d --init --name "$lab_name" \
  --pull=never --network none \
  --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges \
  --read-only --tmpfs /tmp:rw,nosuid,nodev,mode=1777,size=8m \
  --mount "type=bind,source=$(pwd)/scripts/service_health_lab.py,target=/usr/local/bin/service_health_lab.py,readonly" \
  --health-cmd='python -B /usr/local/bin/service_health_lab.py check --port 18080 --endpoint ready --timeout 1' \
  --health-interval=2s --health-timeout=3s --health-retries=2 \
  python:3.12-slim \
  python -B /usr/local/bin/service_health_lab.py serve --port 18080 --ready-file /tmp/lab-ready
```

Continue only if your image check and `docker run` succeed. Wait for the healthcheck to run at least twice (timing depends on the VM):

```bash
sleep 6
docker inspect --format '{{.State.Status}} {{.State.Health.Status}}' "$lab_name"
docker exec "$lab_name" python -B /usr/local/bin/service_health_lab.py check --port 18080
echo "combined exit: $?"
```

Expected `running unhealthy` (initially `running starting` is possible) and HTTP 200/503. Create **only** the disposable marker inside this lab container:

```bash
docker exec "$lab_name" python -B -c 'from pathlib import Path; Path("/tmp/lab-ready").touch()'
sleep 4
docker inspect --format '{{.State.Status}} {{.State.Health.Status}}' "$lab_name"
docker exec "$lab_name" python -B /usr/local/bin/service_health_lab.py check --port 18080
echo "combined exit: $?"
```

Expected `running healthy` and both HTTP statuses 200. Recheck after another interval if still transitioning. Docker's healthcheck uses a fixed valid `check` command: 0 signals success and 1 signals failure; 2 is reserved for Docker healthcheck purposes and is not used as a health verdict here. Stop only the container created in this exercise; `--rm` removes that disposable container on exit:

```bash
docker stop "$lab_name"
```

The filtered `docker inspect` format intentionally shows only two status fields. Do not publish full inspect output, container IDs, environment variables, real service logs, or host/network information. Never mount a Docker socket, other application directories or credentials for this lab.

## Validation and limitations

On **9 December 2026**, the AI-assisted implementation passed **21 new tests** in a separate Python 3.12.16 Linux validation environment, including actual loopback HTTP, a refused connection to a lab-created socket, a wrong service response, HTTP errors, non-followed redirects, bounded response reads, malformed/truncated responses and CLI behavior. Timeout and other error paths also use deterministic mocks. All **95 repository tests** passed (74 previous plus 21 new). The committed report is actual `demo` output, not a fabricated screenshot. A separate `serve`/`check` CLI smoke test confirmed the same 1-to-0 exit transition and clean shutdown of the test listener. The environment denied `ss` access to netlink; the tests instead verified the bind address and actual TCP/HTTP responses. The `ss` observation in the manual lab is for the user's own VM.

This small demo does not test DNS, TLS, load balancers, real dependencies, container-to-container reachability, or production monitoring. A readiness marker is deliberately synthetic, not a health guarantee. Docker-specific execution remains to be independently reproduced. The code, documentation and test-environment execution are AI-assisted contributions to Jils Roy's learning portfolio, not evidence of his independent lab completion, professional deployment or certification.

**Next personal evidence step:** independently complete the 20-minute lab. Add a short Markdown note containing only the actual date, before/after HTTP statuses, exit codes, whether recovery required a restart, and your own explanation of one diagnostic choice. Check the note for sensitive information before committing it. Keep any raw terminal output or operational data private.

## References

- [Dockerfile HEALTHCHECK reference](https://docs.docker.com/reference/dockerfile/#healthcheck) — health status, retry behavior and exit codes.
- [Docker run command](https://docs.docker.com/reference/cli/docker/container/run/) — healthcheck and isolation flags.
- [Docker none network driver](https://docs.docker.com/engine/network/drivers/none/) — loopback-only container networking.

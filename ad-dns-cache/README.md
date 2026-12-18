# Active Directory DNS cache lab

**Ticket** — A branch PC can resolve the domain controller's IPv4 address. The DNS team has restored its LDAP service record. Why does the branch still report that it cannot find a domain controller?

Replay the incident in seconds with Python 3.10+ and the standard library. All names, times and replies are synthetic. The program makes no network requests and leaves the system DNS cache alone.

[View the generated report](example.md) · [Inspect the timeline](queries.csv) · [Windows AD runbook](../docs/windows-ad-lab.md)

## Read the evidence

An A record answers “What IPv4 address belongs to this host?” The SRV record at `_ldap._tcp.dc._msdcs.ad.example.test.` answers “Which host and port offer this directory service?” The lab publishes that SRV record at second 30. The branch resolver asked too early and saved the negative reply.

| Second | Observation | What it tells support |
|---:|---|---|
| 0 | Branch gets `NXDOMAIN` for the locator | The queried name did not exist at that time. The resolver keeps the answer for 120 seconds. |
| 5 | The DC's AAAA lookup yields `NODATA`, then A succeeds | The name exists. Missing IPv6 data leaves the IPv4 lookup independent. |
| 35 | Control gets the SRV answer. Branch still returns `NXDOMAIN`. | Same zone, different cache histories. The branch entry has 85 seconds left. |
| 119 → 120 | Branch goes from one second left to an answer | Repeated cache hits kept the original deadline. |

For a support handoff, record the resolver, exact query type, result, time and remaining lifetime. Compare the affected path with an approved reference. After expiry, retry through the affected resolver and verify the original user task separately.

## How the code works

[The script](dns_cache.py) reads [queries.csv](queries.csv) in time order. `zone_answer()` models the records available at each second. `replay()` uses a dictionary of expiry times per resolver. In this single-class DNS model, `NXDOMAIN` covers every type at the same name, while `NODATA` covers only the requested type.

The negative lifetime is the smaller of the start of authority (SOA) record's TTL and its MINIMUM field. Here that is `min(300, 120) = 120` seconds. A cache hit uses only the time left. At zero the resolver asks the zone again. The **Zone now** column is a teaching aid that shows the answer a fresh query would get. A real cache hit does not consult the zone.

## 20-minute exercise

Use Bash in an authorized lab. From the repository root, enter this folder. On Windows you can run the commands in WSL.

### 1. Reproduce the incident · 5 minutes

```bash
cd ad-dns-cache
python3 -m unittest -v
python3 dns_cache.py
python3 dns_cache.py | diff -u example.md -
```

Expect 14 passing tests, three replies that differ from the current zone, and no diff. Find the first successful SRV check for each resolver. A completed replay exits 0 even when the scenario contains failures. Invalid CLI arguments or CSV input return 2.

### 2. Predict the next lookup · 5 minutes

```bash
python3 dns_cache.py --soa-minimum 45
```

At second 35 the branch has 10 seconds left. Its entry expires at 45, but the first recorded success is at 60. Explain why reporting a confirmed recovery at 45 would overstate the evidence.

### 3. Miss the repair by five seconds · 10 minutes

```bash
python3 dns_cache.py --publish-at 125
later=$(mktemp)
cat queries.csv > "$later"
printf '%s\n' 155,control,locator,SRV 155,branch,locator,SRV \
  239,branch,locator,SRV 240,branch,locator,SRV >> "$later"
python3 dns_cache.py --queries "$later" --publish-at 125
rm -- "$later"
```

In the first run all replies agree with the zone, yet neither resolver has an SRV answer. At second 120 the branch receives a second negative reply and starts another 120-second timer. In the extended run, control succeeds at 155 while the branch still has 85 seconds left. **Success check** — the branch returns `NXDOMAIN` at 239 and `ANSWER` at 240. Write a two-sentence ticket update explaining why the two locations recovered at different times.

**Interview question** — Why can a lookup of the DC's host name work while AD discovery still fails?

**Answer** — The host address and the LDAP service record are separate lookups. I would compare the SRV answers and remaining TTL through the affected and reference resolvers, then retest through the affected path. A successful lookup alone cannot confirm sign-in.

**Your evidence** — Repeat step 2 with `--soa-minimum 60`. Record the simulated results at 35 and 60 and your own explanation of expiry in a short Markdown note. Keep only the fictional labels and timing values.

## Limits and provenance

This exercise models one DNS class, two independent resolvers and negative caching for exact names. It omits positive caching, aliases, resolver-specific TTL caps, replication, network failures, site selection, Netlogon caches and authentication. Each run starts with empty caches.

AI-assisted implementation and documentation. The example was generated by the script in a separate Linux test environment using Python 3.12.16. The tests and exercise ran there on 18 December 2026. Jils Roy's own lab reproduction is still pending. No live Windows domain or production environment was used.

[Microsoft Learn on domain controller SRV records](https://learn.microsoft.com/en-us/troubleshoot/windows-server/networking/verify-srv-dns-records-have-been-created) · [RFC 2308, sections 3–5](https://www.rfc-editor.org/rfc/rfc2308.html#section-3) · [Portfolio index](../README.md#start-here)

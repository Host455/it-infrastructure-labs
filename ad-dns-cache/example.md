# AD discovery with simulated DNS replies

- `dc` is `dc01.ad.example.test.` with A `192.0.2.10` only.
- `locator` is `_ldap._tcp.dc._msdcs.ad.example.test.` with SRV `0 100 389 dc01.ad.example.test.` from t=30s.
- Negative TTL = min(300, 120) = 120s.

| t (s) | Resolver | Query | Zone now | Seen | Source | Negative TTL left (s) |
|---:|---|---|---|---|---|---:|
| 0 | branch | locator SRV | NXDOMAIN | NXDOMAIN | zone | 120 |
| 5 | branch | dc AAAA | NODATA | NODATA | zone | 120 |
| 5 | branch | dc A | ANSWER | ANSWER | zone | 0 |
| 35 | control | locator SRV | ANSWER | ANSWER | zone | 0 |
| 35 | branch | locator SRV | ANSWER | NXDOMAIN | cache | 85 |
| 60 | branch | locator SRV | ANSWER | NXDOMAIN | cache | 60 |
| 119 | branch | locator SRV | ANSWER | NXDOMAIN | cache | 1 |
| 120 | branch | locator SRV | ANSWER | ANSWER | zone | 0 |

**3 of 8** replies differed from the zone at query time.

- Last SRV check via **branch** at t=120s returned ANSWER.
- Last SRV check via **control** at t=35s returned ANSWER.

# Network support and troubleshooting

[Back to portfolio](../README.md)

## Training scope

Networking lab practice covered TCP/IP, subnetting, routing/switching, VLAN and NAT concepts, DNS/DHCP, Wireshark and basic connectivity troubleshooting. This runbook is a reproducible diagnostic sequence for an authorized test network.

## Triage sequence

| Layer or service | Linux check | Windows check | Interpret before changing anything |
| --- | --- | --- | --- |
| Link and addressing | `ip -br addr` | `ipconfig /all` | Interface state, addressing, subnet and DHCP configuration |
| Routing | `ip route` | `route print` | Correct next hop and default gateway for the destination |
| Reachability | `ping -c 4 <lab-gateway>` | `ping <lab-gateway>` | Local path; ICMP can be filtered even when a service works |
| DNS | `getent hosts <lab-hostname>` | `Resolve-DnsName <lab-hostname>` | Resolver choice, DNS response and name-to-address match |
| Service | `ss -lntup` (on the server) | `Test-NetConnection <lab-hostname> -Port 443` | Listener and port reachability; a reachable port is not an application-health check |
| Logs | `journalctl -p warning -b` | Event Viewer | Specific errors and their time relationship to the issue |

Replace angle-bracket placeholders with the hostnames and addresses of systems you are authorized to use.

## Example incident (illustrative, not a captured incident)

**Symptom:** A test client can reach a server IP but cannot access the service by hostname.

1. Verify resolver configuration; check DNS lookup results and expected records.
2. Compare the resolved address with the intended server address.
3. If the hostname resolves correctly, verify the destination port and service; look for application errors.
4. If a lookup fails, diagnose the resolver, record type, or network path before flushing caches or changing DNS settings.
5. Test again after an approved correction and document before/after results.

## Packet analysis in a lab

For a focused, executable exercise on DHCP lease conflicts, address-pool capacity, exclusions and reservations, see the [DHCP scope and lease health check](dhcp-scope-audit.md). It includes synthetic data and a 20-minute offline lab.

Useful Wireshark display filters include `dns`, `dhcp`, `icmp`, and `tcp.flags.syn == 1 && tcp.flags.ack == 0`. Capture only traffic from an authorized isolated lab interface. Use the filters to identify request/response pairs and connectivity symptoms. Do not publish captures containing user data, addresses, tokens or other private information.

**Evidence status:** practice areas are based on training records. The incident and diagnostic table are reference exercises, not results from a live customer network.

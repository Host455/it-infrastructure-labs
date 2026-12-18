# Windows Server & Active Directory — lab case study

[Back to portfolio](../README.md)

## Work practised

During Windows Server and Active Directory training at SMEClabs and a virtualized learning lab, I practised AD DS/domain controller setup, domain users and security groups, organizational units, password resets, Group Policy, DNS and domain joining. The following is a reference procedure for reproducing and validating that work, not a transcript of a deployed enterprise environment.

## Reference topology

```text
Isolated virtual network
  DC01 (Windows Server)                   CLIENT01 (Windows client)
  AD DS + DNS              <---------->   Domain member
  Domain: ad.example.test                 DNS points to DC01
```

Names are illustrative. Use an isolated lab network and your own authorized lab addressing. Never publish real domain names, credentials, or directory exports.

## Administration workflow

| Step | Practice task | What to validate |
| --- | --- | --- |
| 1 | Install the AD DS and DNS roles; create an isolated test forest | Domain controller and DNS service healthy |
| 2 | Create an OU, test users and a test security group | Correct OU placement and intended group membership |
| 3 | Reset a lab user's password and test account administration | Authorized test user can authenticate |
| 4 | Configure a harmless test GPO and link it to the test OU | Resultant policy appears for intended test user/computer |
| 5 | Point the client DNS at the lab DC; join the test domain | Domain discovery, join, authentication and policy refresh |
| 6 | Document connectivity, DNS and authentication checks | Repeatable troubleshooting record |

## Validation checklist

From an authorized Windows Server with the AD and Group Policy modules installed:

```powershell
Get-ADDomain
Get-ADUser -Filter * -SearchBase "OU=Lab,DC=ad,DC=example,DC=test"
Get-ADGroupMember -Identity "Lab-Helpdesk"
Get-GPO -All
```

The OU and group names are examples; create or substitute them in your own lab before running the queries.

From the lab client:

```powershell
Get-DnsClientServerAddress -AddressFamily IPv4
Resolve-DnsName -Type SRV _ldap._tcp.dc._msdcs.ad.example.test
nltest /dsgetdc:ad.example.test
Test-NetConnection -ComputerName dc01.ad.example.test -Port 389
w32tm /query /status
gpresult /r
```

## Troubleshooting a domain join or sign-in

Try the [Active Directory DNS cache lab](../ad-dns-cache/README.md) to see why a client can resolve a DC's IPv4 address yet still fail to discover the directory service after a DNS repair.

1. Confirm client IP configuration, the client-to-DC network path and the DC's DNS service.
2. Confirm that the client uses the AD DNS resolver, not an unrelated public DNS server. Check service records and domain discovery.
3. Check domain connectivity, time synchronization and the account's status. Kerberos can fail when clocks are too far apart.
4. Verify required policy scope and group membership. Check security and system event logs for specific errors.
5. Record each observed result before changing configuration; escalate unresolved directory or production problems.

## Next lab: account lifecycle review

Apply the account administration concepts to the [read-only AD account review utility](ad-account-audit.md). Practice with fictional account records, reproducible thresholds and tested JSON findings; no live directory access is required.

## Skills supported

Windows Server, AD DS, RBAC concepts, DNS/DHCP fundamentals, GPO, VMware Workstation, structured troubleshooting and technical documentation.

**Evidence status:** training and lab activities are documented in my professional records. The topology, commands and names above are a reproduction guide; no original screenshots or exported directory data are included.

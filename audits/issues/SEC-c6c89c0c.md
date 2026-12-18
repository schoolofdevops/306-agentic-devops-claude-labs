---
id: SEC-c6c89c0c
check: open_ingress
resource: sg-2b6295af789e46111
port: 1194
severity: high
status: open
first_seen: 2026-12-18T101058Z
last_seen: 2026-12-18T101058Z
nights_seen: 1
---
# northstar-legacy-vpn (sg-2b6295af789e46111) allows UDP 1194 from ::/0 (IPv6 internet)

## Evidence

```text
aws ec2 describe-security-groups: GroupName "northstar-legacy-vpn", IpPermissions: {IpProtocol udp, FromPort 1194, ToPort 1194, IpRanges [], Ipv6Ranges [{CidrIpv6 ::/0}]}. Port is not 80/443, so no exception applies.
```

## Proposed fix

If the old VPN is retired, remove the group and its ingress from account/ Terraform. If it is still needed, limit the Ipv6Ranges ingress to a specific prefix or decommission it.

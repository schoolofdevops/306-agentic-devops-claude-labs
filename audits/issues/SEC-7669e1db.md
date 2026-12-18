---
id: SEC-7669e1db
check: open_ingress
resource: sg-04adaf2c7265d2493
port: 22
severity: high
status: open
first_seen: 2026-12-18T100132Z
last_seen: 2026-12-18T101058Z
nights_seen: 4
---
# northstar-admin allows SSH (22/tcp) from the whole internet (0.0.0.0/0)

## Evidence

```text
aws ec2 describe-security-groups --output json: group sg-04adaf2c7265d2493 (GroupName northstar-admin, Description 'admin access') IpPermissions: IpProtocol tcp, FromPort 22, ToPort 22, IpRanges [{CidrIp 0.0.0.0/0}]. The group has no exposure=public-web tag, so the exemption does not apply.
```

## Proposed fix

In the Terraform code for the northstar-admin security group, replace the 0.0.0.0/0 cidr_blocks on the port 22 ingress rule with the admin source range (or a bastion/SSM-only design, with no inbound 22 at all). Reviewed PR only; do not change the account by hand.

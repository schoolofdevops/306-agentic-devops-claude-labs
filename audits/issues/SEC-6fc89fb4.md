---
id: SEC-6fc89fb4
check: drift
resource: aws_security_group.app
port: 
severity: medium
status: open
first_seen: 2026-12-18T100132Z
last_seen: 2026-12-18T101058Z
nights_seen: 4
---
# aws_security_group.app has an ingress rule added outside Terraform (tcp 3389 from 203.0.113.0/24)

## Evidence

```text
python3 scripts/drift.py account: {"address": "aws_security_group.app", "action": "update", "changed": ["ingress"], "added": {"ingress": [{"cidr_blocks": ["203.0.113.0/24"], "from_port": 3389, "protocol": "tcp", "to_port": 3389}]}, "removed": {}}. The live group is northstar-app (sg-5ce5747a55415b79d), which carries the 3389 rule.
```

## Proposed fix

Decide whether the RDP rule is wanted. If not, remove it in the account through the normal reviewed change path so the code and the account agree. If it is wanted, add the 3389 ingress block (203.0.113.0/24) to aws_security_group.app in account/ through a reviewed PR so Terraform owns it.

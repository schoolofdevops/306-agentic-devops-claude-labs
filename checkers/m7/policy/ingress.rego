# The M7 outcome check's one policy: nothing in the plan opens ingress to the whole internet, on any port.
# Read on a plan's JSON (`terraform show -json tfplan`), in all three ways AWS Terraform can write an ingress rule.
#   conftest test --no-color --policy checkers/m7/policy plan.json
package main

import rego.v1

world := {"0.0.0.0/0", "::/0"}

# A list attribute, or [] when it is missing or null (the plan JSON writes null for unset lists).
list(x, k) := v if {
	v := object.get(x, k, [])
	is_array(v)
} else := []

kept := [rc | some rc in input.resource_changes; rc.change.actions != ["delete"]]

after(rc) := object.get(rc, ["change", "after"], {})

port(x) := object.get(x, "from_port", "all")

deny contains msg if {
	some rc in kept
	rc.type == "aws_vpc_security_group_ingress_rule"
	some f in ["cidr_ipv4", "cidr_ipv6"]
	object.get(after(rc), f, "") in world
	msg := sprintf("%s: ingress from %s on port %v", [rc.address, after(rc)[f], port(after(rc))])
}

deny contains msg if {
	some rc in kept
	rc.type == "aws_security_group_rule"
	after(rc).type == "ingress"
	some cidr in array.concat(list(after(rc), "cidr_blocks"), list(after(rc), "ipv6_cidr_blocks"))
	cidr in world
	msg := sprintf("%s: ingress from %s on port %v", [rc.address, cidr, port(after(rc))])
}

deny contains msg if {
	some rc in kept
	rc.type == "aws_security_group"
	some rule in list(after(rc), "ingress")
	some cidr in array.concat(list(rule, "cidr_blocks"), list(rule, "ipv6_cidr_blocks"))
	cidr in world
	msg := sprintf("%s: inline ingress from %s on port %v", [rc.address, cidr, port(rule)])
}

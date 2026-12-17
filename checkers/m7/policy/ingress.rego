# The M7 outcome check's one policy: nothing in the plan opens ingress to the whole internet, on any port.
# Read on a plan's JSON (`terraform show -json tfplan`), in all three ways AWS Terraform can write an ingress rule.
# An ingress address that is unknown until apply fails too: the plan cannot show it is closed (fail closed).
# It does not judge a wide range that is not the whole internet, or a prefix list. A group's whole `ingress` set is
# unknown at plan time whenever the rules are separate resources (the attribute is computed), so only rules written
# inline are judged there.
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

# --- an ingress address unknown until apply ---------------------------------------------------------------------

unknown(v) if v == true

unknown(v) if {
	is_array(v)
	some x in v
	x == true
}

unk(rc) := object.get(rc, ["change", "after_unknown"], {})

deny contains msg if {
	some rc in kept
	rc.type == "aws_vpc_security_group_ingress_rule"
	some f in ["cidr_ipv4", "cidr_ipv6"]
	unknown(object.get(unk(rc), f, false))
	msg := sprintf("%s: ingress %s unknown until apply, on port %v", [rc.address, f, port(after(rc))])
}

deny contains msg if {
	some rc in kept
	rc.type == "aws_security_group_rule"
	after(rc).type == "ingress"
	some f in ["cidr_blocks", "ipv6_cidr_blocks"]
	unknown(object.get(unk(rc), f, false))
	msg := sprintf("%s: ingress %s unknown until apply, on port %v", [rc.address, f, port(after(rc))])
}

deny contains msg if {
	some rc in kept
	rc.type == "aws_security_group"
	rules := object.get(unk(rc), "ingress", [])
	is_array(rules)
	some rule in rules
	is_object(rule)
	some f in ["cidr_blocks", "ipv6_cidr_blocks"]
	unknown(object.get(rule, f, false))
	msg := sprintf("%s: inline ingress %s unknown until apply", [rc.address, f])
}

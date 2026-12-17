# Northstar's house rules for Terraform on AWS, checked on a plan's JSON (`terraform show -json tfplan`).
#   conftest test --no-color --policy policy plan.json
# They read the planned values (`resource_changes[].change.after`), so variables and defaults are already resolved.
package main

import rego.v1

world := {"0.0.0.0/0", "::/0"}

# A list attribute, or [] when it is missing or null (the plan JSON writes null for unset lists).
list(x, k) := v if {
	v := object.get(x, k, [])
	is_array(v)
} else := []

changes := [rc | some rc in input.resource_changes; not deleting(rc)]

deleting(rc) if rc.change.actions == ["delete"]

after(rc) := object.get(rc, ["change", "after"], {})

of_type(t) := [rc | some rc in changes; rc.type == t]

# 1. Nothing is open to the whole internet, on any port.
deny contains msg if {
	some rc in of_type("aws_vpc_security_group_ingress_rule")
	some f in ["cidr_ipv4", "cidr_ipv6"]
	object.get(after(rc), f, "") in world
	msg := sprintf("%s: ingress from %s (port %v); house rule 3 allows only admin_cidrs or another security group", [rc.address, after(rc)[f], object.get(after(rc), "from_port", "all")])
}

deny contains msg if {
	some rc in of_type("aws_security_group_rule")
	after(rc).type == "ingress"
	some cidr in array.concat(list(after(rc), "cidr_blocks"), list(after(rc), "ipv6_cidr_blocks"))
	cidr in world
	msg := sprintf("%s: ingress from %s (port %v); house rule 3 allows only admin_cidrs or another security group", [rc.address, cidr, after(rc).from_port])
}

deny contains msg if {
	some rc in of_type("aws_security_group")
	some rule in list(after(rc), "ingress")
	some cidr in array.concat(list(rule, "cidr_blocks"), list(rule, "ipv6_cidr_blocks"))
	cidr in world
	msg := sprintf("%s: inline ingress from %s (port %v); house rule 3 allows only admin_cidrs or another security group", [rc.address, cidr, rule.from_port])
}

# 2. No NAT gateway in the sandbox: it costs money every hour and nothing here needs it.
deny contains msg if {
	some rc in of_type("aws_nat_gateway")
	msg := sprintf("%s: a NAT gateway (house rule 2)", [rc.address])
}

# 3. Buckets are private: one public access block per bucket, all four settings true.
deny contains msg if {
	count(of_type("aws_s3_bucket")) > count(of_type("aws_s3_bucket_public_access_block"))
	msg := sprintf("%d bucket(s) but %d public access block(s) (house rule 5)", [count(of_type("aws_s3_bucket")), count(of_type("aws_s3_bucket_public_access_block"))])
}

deny contains msg if {
	some rc in of_type("aws_s3_bucket_public_access_block")
	some f in ["block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"]
	object.get(after(rc), f, false) != true
	msg := sprintf("%s: %s is not true (house rule 5)", [rc.address, f])
}

# 4. The database is private, encrypted, and its password is not in code or state.
deny contains msg if {
	some rc in of_type("aws_db_instance")
	object.get(after(rc), "publicly_accessible", false) == true
	msg := sprintf("%s: publicly_accessible is true (house rule 6)", [rc.address])
}

deny contains msg if {
	some rc in of_type("aws_db_instance")
	object.get(after(rc), "storage_encrypted", false) != true
	msg := sprintf("%s: storage_encrypted is not true (house rule 6)", [rc.address])
}

deny contains msg if {
	some rc in of_type("aws_db_instance")
	object.get(after(rc), "manage_master_user_password", false) != true
	msg := sprintf("%s: manage_master_user_password is not true, so a password is in code or state (house rule 6)", [rc.address])
}

# 5. Hosts: small, IMDSv2 only.
allowed_types := {"t3.micro", "t4g.micro"}

deny contains msg if {
	some rc in of_type("aws_instance")
	not after(rc).instance_type in allowed_types
	msg := sprintf("%s: instance_type %v (house rule 7 allows t3.micro or t4g.micro)", [rc.address, after(rc).instance_type])
}

deny contains msg if {
	some rc in of_type("aws_instance")
	not imdsv2(after(rc))
	msg := sprintf("%s: IMDSv2 is not required (metadata_options.http_tokens, house rule 7)", [rc.address])
}

imdsv2(a) if {
	some m in list(a, "metadata_options")
	m.http_tokens == "required"
}

# 6. Everything that takes tags says who owns it.
required_tags := {"Project", "Environment", "Owner", "ManagedBy"}

deny contains msg if {
	some rc in changes
	tags := object.get(after(rc), "tags_all", null)
	is_object(tags)
	missing := required_tags - {k | some k, _ in tags}
	count(missing) > 0
	msg := sprintf("%s: missing tags %v (house rule, section 3)", [rc.address, sort(missing)])
}

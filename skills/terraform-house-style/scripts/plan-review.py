#!/usr/bin/env python3
"""Review a Terraform plan (the JSON from `terraform show -json tfplan`) and say which lines must stop a merge.

  python3 plan-review.py plan.json

Prints one line per change: BLOCK (stops the merge), REVIEW (a person reads it), or ok. Ends with a verdict line.
Exit code 1 when there is at least one BLOCK, 0 otherwise. Read-only: it never runs terraform.

What it sees, and what it does not: a data store (database, bucket, volume, table, file system, cache) replaced or
destroyed; anything destroyed and not recreated; an ingress rule whose address in the plan is 0.0.0.0/0 or ::/0; an
IAM policy whose JSON (the `policy` argument) allows "Action": "*". An address unknown until apply is a REVIEW line.
It does not see a wide range that is not the whole internet, a prefix list, "iam:*"-style service wildcards or a
policy built elsewhere: those are REVIEW lines at most, and a person reads them.
"""
import json
import sys

STATEFUL = ("aws_db_instance", "aws_rds_cluster", "aws_s3_bucket", "aws_ebs_volume", "aws_dynamodb_table",
            "aws_efs_file_system", "aws_elasticache_cluster", "aws_elasticache_replication_group")
WORLD = {"0.0.0.0/0", "::/0"}


def is_stateful(rtype):
    # aws_s3_bucket itself holds data; its settings resources (aws_s3_bucket_versioning, ...) do not
    return rtype in STATEFUL


def open_ingress(rc):
    after = (rc.get("change") or {}).get("after") or {}
    t = rc.get("type")
    if t == "aws_vpc_security_group_ingress_rule":
        return after.get("cidr_ipv4") in WORLD or after.get("cidr_ipv6") in WORLD
    if t == "aws_security_group_rule" and after.get("type") == "ingress":
        return bool(WORLD & set((after.get("cidr_blocks") or []) + (after.get("ipv6_cidr_blocks") or [])))
    if t == "aws_security_group":
        for rule in after.get("ingress") or []:
            if WORLD & set((rule.get("cidr_blocks") or []) + (rule.get("ipv6_cidr_blocks") or [])):
                return True
    return False


def _unknown(v):
    return v is True or (isinstance(v, list) and any(_unknown(x) for x in v))


def unknown_ingress(rc):
    """An ingress rule whose address is not known until apply: the plan cannot show that it is closed."""
    unk = (rc.get("change") or {}).get("after_unknown") or {}
    t = rc.get("type")
    after = (rc.get("change") or {}).get("after") or {}
    if t == "aws_vpc_security_group_ingress_rule":
        return _unknown(unk.get("cidr_ipv4")) or _unknown(unk.get("cidr_ipv6"))
    if t == "aws_security_group_rule" and after.get("type") == "ingress":
        return _unknown(unk.get("cidr_blocks")) or _unknown(unk.get("ipv6_cidr_blocks"))
    if t == "aws_security_group":
        # a group's whole ingress set is computed (unknown) whenever its rules are separate resources: judge only
        # rules written inline
        rules = unk.get("ingress")
        for rule in rules if isinstance(rules, list) else []:
            if isinstance(rule, dict) and (_unknown(rule.get("cidr_blocks")) or _unknown(rule.get("ipv6_cidr_blocks"))):
                return True
    return False


def star_policy(rc):
    after = (rc.get("change") or {}).get("after") or {}
    doc = after.get("policy")
    if not isinstance(doc, str):
        return False
    try:
        stmts = json.loads(doc).get("Statement", [])
    except (ValueError, AttributeError):
        return False
    stmts = stmts if isinstance(stmts, list) else [stmts]
    for s in stmts:
        acts = s.get("Action", [])
        acts = acts if isinstance(acts, list) else [acts]
        if s.get("Effect") == "Allow" and "*" in acts:
            return True
    return False


def review(plan):
    lines = []
    for rc in plan.get("resource_changes") or []:
        actions = (rc.get("change") or {}).get("actions") or []
        addr, rtype = rc.get("address"), rc.get("type", "")
        if actions in (["no-op"], ["read"]):
            continue
        replace = "delete" in actions and "create" in actions
        why = ""
        paths = (rc.get("change") or {}).get("replace_paths") or []
        if paths:
            why = " (forced by " + ", ".join(".".join(str(p) for p in path) for path in paths) + ")"
        # BLOCK reasons first, whatever else is true of the change (a replaced rule can also open ingress)
        if replace and is_stateful(rtype):
            lines.append(("BLOCK", f"{addr} will be REPLACED{why}: it holds data, and the new one starts empty"))
        elif actions == ["delete"] and is_stateful(rtype):
            lines.append(("BLOCK", f"{addr} will be DESTROYED: it holds data"))
        elif actions == ["delete"]:
            lines.append(("BLOCK", f"{addr} will be destroyed and not recreated: say in the change that this is meant"))
        elif open_ingress(rc):
            lines.append(("BLOCK", f"{addr} opens ingress to the whole internet"))
        elif star_policy(rc):
            lines.append(("BLOCK", f"{addr} allows every action (\"Action\": \"*\")"))
        elif unknown_ingress(rc):
            lines.append(("REVIEW", f"{addr} will be {'/'.join(actions)}d: its ingress address is unknown until apply, "
                                    "so the plan cannot show it is closed"))
        elif replace:
            lines.append(("REVIEW", f"{addr} will be replaced{why}"))
        elif rtype.startswith(("aws_security_group", "aws_vpc_security_group")) or rtype.startswith("aws_iam"):
            lines.append(("REVIEW", f"{addr} will be {'/'.join(actions)}d: access changes"))
        else:
            lines.append(("ok", f"{addr} will be {'/'.join(actions)}d"))
    return lines


def main(path):
    with open(path) as f:
        plan = json.load(f)
    lines = review(plan)
    for level, text in lines:
        print(f"{level:6} {text}")
    blocks = sum(1 for level, _ in lines if level == "BLOCK")
    reviews = sum(1 for level, _ in lines if level == "REVIEW")
    if blocks:
        print(f"verdict: STOP the merge ({blocks} BLOCK, {reviews} REVIEW)")
        return 1
    print(f"verdict: a person reads {reviews} REVIEW line(s), then it may merge" if reviews else
          "verdict: nothing here stops the merge; a person still reads the plan")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))

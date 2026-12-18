"""drift.py turns a refresh-only plan into one line per drifted resource."""
from .scripts import load

drift = load("skills/security-audit/scripts/drift.py")

PLAN = {
    "prior_state": {"values": {"root_module": {"resources": [
        {"address": "aws_security_group.app", "mode": "managed"},
        {"address": "aws_s3_bucket.assets", "mode": "managed"},
        {"address": "data.aws_caller_identity.me", "mode": "data"},
    ]}}},
    "resource_drift": [
        {"address": "aws_security_group.app", "change": {
            "actions": ["update"],
            "before": {"name": "northstar-app", "ingress": [{"from_port": 8080}]},
            "after": {"name": "northstar-app", "ingress": [{"from_port": 8080}, {"from_port": 3389}]}}},
    ],
}


def test_one_line_per_drifted_resource_with_changed_attributes():
    rows = drift.parse(PLAN)
    assert [(r["address"], r["action"], r["changed"]) for r in rows] == [("aws_security_group.app", "update", ["ingress"])]
    assert rows[0]["added"] == {"ingress": [{"from_port": 3389}]}


def test_counts_managed_resources_read():
    assert drift.resources_read(PLAN) == 2


def test_no_drift_is_an_empty_list():
    assert drift.parse({"prior_state": PLAN["prior_state"]}) == []


def test_deleted_resource_is_reported():
    plan = {"resource_drift": [{"address": "aws_eip.spare", "change": {"actions": ["delete"], "before": {"a": 1}, "after": None}}]}
    assert drift.parse(plan) == [{"address": "aws_eip.spare", "action": "delete", "changed": []}]


def test_list_attributes_show_what_was_added_and_removed():
    plan = {"resource_drift": [{"address": "aws_security_group.app", "change": {
        "actions": ["update"],
        "before": {"ingress": [{"from_port": 8080, "cidr_blocks": ["10.0.0.0/16"]}]},
        "after": {"ingress": [{"from_port": 8080, "cidr_blocks": ["10.0.0.0/16"]},
                              {"from_port": 3389, "cidr_blocks": ["203.0.113.0/24"]}]}}}]}
    row = drift.parse(plan)[0]
    assert row["added"] == {"ingress": [{"from_port": 3389, "cidr_blocks": ["203.0.113.0/24"]}]}
    assert row["removed"] == {}


def test_scalar_attributes_show_before_and_after():
    plan = {"resource_drift": [{"address": "aws_instance.web", "change": {
        "actions": ["update"], "before": {"instance_type": "t3.micro"}, "after": {"instance_type": "t3.large"}}}]}
    row = drift.parse(plan)[0]
    assert row["values"] == {"instance_type": ["t3.micro", "t3.large"]}

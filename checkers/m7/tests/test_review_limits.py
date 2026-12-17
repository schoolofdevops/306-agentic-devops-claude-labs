"""Offline tests for the limits Codex's review found (2026-12-17): a replaced rule that opens ingress, an address
that is unknown until apply, and Your call's "the hosts that exist are not replaced"."""
import importlib.util
import json
from pathlib import Path

import pytest

from checkers.m7 import check

LABS = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "plan_review", LABS / "skills" / "terraform-house-style" / "scripts" / "plan-review.py")
plan_review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_review)

conftest = pytest.mark.skipif(not check.find_tool("conftest"), reason="conftest not installed (checkers/m7/tools.sh)")


def rc(address, rtype, actions, after, after_unknown=None, replace_paths=None):
    change = {"actions": actions, "before": None, "after": after, "after_unknown": after_unknown or {}}
    if replace_paths:
        change["replace_paths"] = replace_paths
    return {"address": address, "type": rtype, "name": address.split(".")[-1], "change": change}


REPLACED_OPEN = {"resource_changes": [
    rc("aws_security_group_rule.ssh", "aws_security_group_rule", ["delete", "create"],
       {"type": "ingress", "from_port": 22, "cidr_blocks": ["0.0.0.0/0"]}, replace_paths=[["cidr_blocks"]])]}

UNKNOWN = {"resource_changes": [
    rc("aws_vpc_security_group_ingress_rule.app", "aws_vpc_security_group_ingress_rule", ["create"],
       {"from_port": 8080}, {"cidr_ipv4": True}),
    rc("aws_security_group_rule.old", "aws_security_group_rule", ["create"],
       {"type": "ingress", "from_port": 22, "cidr_blocks": None}, {"cidr_blocks": True}),
    rc("aws_security_group.inline", "aws_security_group", ["create"],
       {"ingress": [{"from_port": 443, "cidr_blocks": [None]}]}, {"ingress": [{"cidr_blocks": [True]}]})]}


def levels(plan):
    return {text.split()[0]: level for level, text in plan_review.review(plan)}


def test_review_blocks_a_replaced_rule_that_opens_ingress():
    assert levels(REPLACED_OPEN) == {"aws_security_group_rule.ssh": "BLOCK"}


def test_review_names_an_address_unknown_until_apply():
    lines = plan_review.review(UNKNOWN)
    assert len(lines) == 3
    for level, text in lines:
        assert level == "REVIEW" and "unknown until apply" in text


@conftest
def test_policy_fails_closed_on_an_address_unknown_until_apply(tmp_path):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(UNKNOWN))
    r = check.check_policy(p)
    assert not r.ok
    text = "\n".join(r.lines)
    for addr in ("aws_vpc_security_group_ingress_rule.app", "aws_security_group_rule.old", "aws_security_group.inline"):
        assert addr in text
    assert "unknown until apply" in text


@conftest
def test_policy_still_catches_a_replaced_open_rule(tmp_path):
    p = tmp_path / "plan.json"
    p.write_text(json.dumps(REPLACED_OPEN))
    assert not check.check_policy(p).ok


def show(hosts):
    return {"format_version": "1.0", "values": {"root_module": {"resources": [], "child_modules": [{
        "address": "module.northstar", "resources": [
            {"address": f"module.northstar.aws_instance.host[{n}]", "mode": "managed", "type": "aws_instance",
             "name": "host", "index": n, "values": {"id": i, "availability_zone": z}}
            for n, (i, z) in enumerate(hosts)]}]}}}


def write(tmp_path, name, doc):
    p = tmp_path / name
    p.write_text(json.dumps(doc))
    return p


def test_yourcall_keeps_the_hosts_that_existed(tmp_path):
    before = write(tmp_path, "before.json", show([("i-a", "us-east-1a"), ("i-b", "us-east-1b")]))
    after = write(tmp_path, "after.json", show([("i-a", "us-east-1a"), ("i-b", "us-east-1b"), ("i-c", "us-east-1a")]))
    r = check.check_yourcall(after, before)
    assert r.ok, r.lines
    assert any("2 host(s) from before still there" in l for l in r.lines)


def test_yourcall_fails_when_a_host_was_replaced(tmp_path):
    before = write(tmp_path, "before.json", show([("i-a", "us-east-1a"), ("i-b", "us-east-1b")]))
    after = write(tmp_path, "after.json", show([("i-a", "us-east-1a"), ("i-x", "us-east-1b"), ("i-c", "us-east-1a")]))
    r = check.check_yourcall(after, before)
    assert not r.ok
    assert any("i-b" in l and "replaced or destroyed" in l for l in r.lines)


def test_yourcall_main_takes_before(tmp_path, capsys):
    before = write(tmp_path, "before.json", show([("i-a", "us-east-1a"), ("i-b", "us-east-1b")]))
    after = write(tmp_path, "after.json", show([("i-a", "us-east-1a"), ("i-b", "us-east-1b"), ("i-c", "us-east-1a")]))
    assert check.main(["yourcall", "--state", str(after), "--before", str(before)]) == 0
    assert "m7 yourcall: PASS" in capsys.readouterr().out

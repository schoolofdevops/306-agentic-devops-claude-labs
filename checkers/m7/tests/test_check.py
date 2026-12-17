"""Offline tests for the M7 checker. No cloud, no emulator, no network.

terraform and the AWS CLI are answered by a fake runner. The policy tests run the real pinned conftest when it is
installed (checkers/m7/tools.sh) and are skipped otherwise.
"""
import json
import shutil
from pathlib import Path

import pytest

from checkers.m7 import check

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


class Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class FakeRunner:
    """Answers a command by the first rule whose words all appear in it."""

    def __init__(self, rules):
        self.rules = rules
        self.calls = []

    def __call__(self, cmd, cwd=None, env=None, timeout=None):
        self.calls.append((list(cmd), cwd, env))
        text = " ".join(cmd)
        for words, answer in self.rules:
            if all(w in text for w in words):
                return answer(cmd) if callable(answer) else answer
        return Proc(127, "", f"no fake for: {text}")


# --- plan: no stateful resource is replaced or destroyed -----------------------------------------------------------

def test_db_replacement_is_found_with_the_attribute_that_forces_it():
    found = check.stateful_changes(load("plan-db-replace.json"))
    assert found == [("module.northstar.aws_db_instance.orders", "replaced", "username")]


def test_bucket_delete_and_create_before_destroy_volume_are_found():
    found = check.stateful_changes(load("plan-bucket-delete.json"))
    assert ("module.northstar.aws_s3_bucket.assets", "destroyed", "") in found
    assert ("module.northstar.aws_ebs_volume.data", "replaced", "availability_zone") in found


def test_updates_noops_and_stateless_replacements_pass():
    assert check.stateful_changes(load("plan-closed.json")) == []


def test_plan_mode_reports_and_fails(tmp_path):
    r = check.check_plan(FIX / "plan-db-replace.json")
    assert not r.ok
    assert any("aws_db_instance.orders" in l and "username" in l for l in r.lines)
    assert check.check_plan(FIX / "plan-closed.json").ok


def test_plan_mode_refuses_a_file_that_is_not_a_plan(tmp_path):
    p = tmp_path / "x.json"
    p.write_text('{"values": {}}')
    r = check.check_plan(p)
    assert not r.ok and "resource_changes" in r.lines[0]
    r = check.check_plan(tmp_path / "missing.json")
    assert not r.ok


# --- policy: no open ingress (conftest) ------------------------------------------------------------------------------

conftest = pytest.mark.skipif(not check.find_tool("conftest"), reason="conftest not installed (checkers/m7/tools.sh)")


@conftest
def test_policy_finds_every_form_of_open_ingress():
    r = check.check_policy(FIX / "plan-open.json")
    assert not r.ok
    text = "\n".join(r.lines)
    assert "aws_security_group.web" in text and "22" in text
    assert "aws_security_group_rule.http" in text
    assert "aws_vpc_security_group_ingress_rule.app6" in text and "::/0" in text
    assert "aws_security_group_rule.out" not in text  # egress to the world is not ingress


@conftest
def test_policy_passes_closed_groups_and_ignores_deleted_rules():
    r = check.check_policy(FIX / "plan-closed.json")
    assert r.ok, r.lines


def test_policy_without_conftest_says_how_to_get_it(monkeypatch):
    monkeypatch.setattr(check, "find_tool", lambda name: None)
    r = check.check_policy(FIX / "plan-open.json")
    assert not r.ok and "tools.sh" in r.lines[0]


# --- tests: terraform test passes -----------------------------------------------------------------------------------

def make_module(root, rel="infra/modules/northstar", tests=True):
    d = root / rel
    (d / "tests").mkdir(parents=True)
    (d / "main.tf").write_text("")
    if tests:
        (d / "tests" / "security.tftest.hcl").write_text("run \"x\" {}\n")
    return d


def test_finds_module_folders_that_have_tests(tmp_path):
    make_module(tmp_path)
    make_module(tmp_path, "infra/modules/empty", tests=False)
    (tmp_path / "infra/modules/flat").mkdir(parents=True)
    (tmp_path / "infra/modules/flat/a.tftest.hcl").write_text("")
    (tmp_path / "infra/modules/northstar/.terraform/modules/x/tests").mkdir(parents=True)
    (tmp_path / "infra/modules/northstar/.terraform/modules/x/tests/t.tftest.hcl").write_text("")
    found = [p.relative_to(tmp_path).as_posix() for p in check.test_dirs(tmp_path)]
    assert found == ["infra/modules/flat", "infra/modules/northstar"]


def test_tests_pass_when_terraform_test_reports_success(tmp_path):
    make_module(tmp_path)
    run = FakeRunner([
        (("terraform", "init"), Proc(0, "Terraform has been successfully initialized!")),
        (("terraform", "test"), Proc(0, "tests/security.tftest.hcl... pass\n\nSuccess! 7 passed, 0 failed.\n")),
    ])
    r = check.check_tests(tmp_path, runner=run)
    assert r.ok, r.lines
    assert "7 passed, 0 failed" in r.lines[0]
    assert run.calls[0][1] == str(tmp_path / "infra/modules/northstar")
    assert "-backend=false" in run.calls[0][0]


def test_tests_fail_on_a_failed_run(tmp_path):
    make_module(tmp_path)
    run = FakeRunner([
        (("terraform", "init"), Proc(0)),
        (("terraform", "test"), Proc(1, "run \"no_open_ingress\"... fail\n\nFailure! 6 passed, 1 failed.\n")),
    ])
    r = check.check_tests(tmp_path, runner=run)
    assert not r.ok and "6 passed, 1 failed" in r.lines[0]
    assert "no test ran" not in r.lines[0]
    assert r.lines[1] == 'failed: run "no_open_ingress"... fail'


def test_tests_fail_when_there_are_none(tmp_path):
    make_module(tmp_path, tests=False)
    r = check.check_tests(tmp_path, runner=FakeRunner([]))
    assert not r.ok and "no terraform test files" in r.lines[0]


def test_zero_tests_is_not_a_pass(tmp_path):
    make_module(tmp_path)
    run = FakeRunner([(("terraform", "init"), Proc(0)), (("terraform", "test"), Proc(0, "Success! 0 passed, 0 failed.\n"))])
    assert not check.check_tests(tmp_path, runner=run).ok


def test_init_failure_is_reported(tmp_path):
    make_module(tmp_path)
    run = FakeRunner([(("terraform", "init"), Proc(1, "", "Error: Failed to query available provider packages"))])
    r = check.check_tests(tmp_path, runner=run)
    assert not r.ok and "init failed" in r.lines[0]


# --- teardown, offline: a recorded state ----------------------------------------------------------------------------

def test_empty_state_means_nothing_left():
    assert check.resources_left(load("tfstate-empty.json")) == []


def test_state_file_lists_managed_resources_only():
    left = check.resources_left(load("tfstate-left.json"))
    assert left == ["module.northstar.aws_db_instance.orders", "module.northstar.aws_instance.host[0]",
                    "module.northstar.aws_instance.host[1]"]


def test_show_json_state_is_read_too():
    left = check.resources_left(load("show-2hosts.json"))
    assert "module.northstar.aws_instance.host[1]" in left and len(left) == 3


def test_teardown_offline_mode(tmp_path):
    assert check.check_teardown_state(FIX / "tfstate-empty.json").ok
    r = check.check_teardown_state(FIX / "tfstate-left.json")
    assert not r.ok and any("aws_db_instance.orders" in l for l in r.lines)


# --- teardown, live: what the cloud (or Floci) still has ------------------------------------------------------------

EMPTY_ANSWERS = {
    "describe-vpcs": {"Vpcs": [{"VpcId": "vpc-default", "IsDefault": True}]},
    "describe-instances": {"Reservations": [{"Instances": [{"InstanceId": "i-old", "State": {"Name": "terminated"}}]}]},
    "describe-db-instances": {"DBInstances": []},
    "list-buckets": {"Buckets": [{"Name": "someone-elses-bucket"}]},
    "describe-addresses": {"Addresses": []},
    "describe-volumes": {"Volumes": []},
    "describe-nat-gateways": {"NatGateways": [{"NatGatewayId": "nat-1", "State": "deleted"}]},
    "describe-security-groups": {"SecurityGroups": [{"GroupId": "sg-d", "GroupName": "default", "VpcId": "vpc-default"}]},
}


def aws_runner(answers):
    def answer(cmd):
        for op, body in answers.items():
            if op in cmd:
                return Proc(0, json.dumps(body))
        return Proc(254, "", "unknown")
    return FakeRunner([(("aws",), answer)])


def test_live_empty_account_passes_and_ignores_defaults_and_terminated():
    run = aws_runner(EMPTY_ANSWERS)
    r = check.check_teardown_live("floci", runner=run)
    assert r.ok, r.lines


def test_live_floci_uses_the_endpoint_and_test_credentials_only():
    run = aws_runner(EMPTY_ANSWERS)
    check.check_teardown_live("floci", runner=run, endpoint="http://localhost:4566")
    for cmd, _, env in run.calls:
        assert "--endpoint-url" in cmd and "http://localhost:4566" in cmd
        assert env["AWS_ACCESS_KEY_ID"] == "test" and env["AWS_SHARED_CREDENTIALS_FILE"] == "/dev/null"
        assert "AWS_PROFILE" not in env


def test_live_aws_uses_the_profile_and_no_endpoint():
    run = aws_runner(EMPTY_ANSWERS)
    check.check_teardown_live("aws", runner=run, profile="sandbox", region="us-east-1")
    for cmd, _, env in run.calls:
        assert "--endpoint-url" not in cmd and "--profile" in cmd and "sandbox" in cmd


def test_live_reports_everything_left():
    answers = dict(EMPTY_ANSWERS)
    answers.update({
        "describe-vpcs": {"Vpcs": [{"VpcId": "vpc-default", "IsDefault": True}, {"VpcId": "vpc-9", "IsDefault": False}]},
        "describe-instances": {"Reservations": [{"Instances": [{"InstanceId": "i-7", "State": {"Name": "stopped"}}]}]},
        "describe-db-instances": {"DBInstances": [{"DBInstanceIdentifier": "northstar-sandbox-orders"}]},
        "list-buckets": {"Buckets": [{"Name": "northstar-sandbox-assets-1a2b"}]},
        "describe-addresses": {"Addresses": [{"AllocationId": "eipalloc-1", "PublicIp": "198.51.100.4"}]},
        "describe-volumes": {"Volumes": [{"VolumeId": "vol-1", "State": "available"}]},
        "describe-nat-gateways": {"NatGateways": [{"NatGatewayId": "nat-2", "State": "available"}]},
    })
    r = check.check_teardown_live("floci", runner=aws_runner(answers))
    assert not r.ok
    text = "\n".join(r.lines)
    for thing in ("vpc-9", "i-7", "northstar-sandbox-orders", "northstar-sandbox-assets-1a2b", "eipalloc-1",
                  "vol-1", "nat-2"):
        assert thing in text
    assert "someone-elses-bucket" not in text


def test_live_says_when_it_cannot_reach_the_endpoint():
    run = FakeRunner([(("aws",), Proc(255, "", "Could not connect to the endpoint URL: \"http://localhost:4566/\""))])
    r = check.check_teardown_live("floci", runner=run)
    assert not r.ok and "could not ask" in r.lines[0]


# --- your call: three hosts in two availability zones ---------------------------------------------------------------

def test_yourcall_three_hosts_in_two_zones_passes():
    assert check.check_yourcall(FIX / "show-3hosts-2az.json").ok


def test_yourcall_needs_three_hosts():
    r = check.check_yourcall(FIX / "show-2hosts.json")
    assert not r.ok and "2 host" in r.lines[0]


def test_yourcall_needs_two_zones():
    r = check.check_yourcall(FIX / "show-3hosts-1az.json")
    assert not r.ok and "1 availability zone" in r.lines[0]


# --- the command line -----------------------------------------------------------------------------------------------

def test_main_plan_exit_codes(capsys):
    assert check.main(["plan", "--plan", str(FIX / "plan-closed.json")]) == 0
    assert "m7 plan: PASS" in capsys.readouterr().out
    assert check.main(["plan", "--plan", str(FIX / "plan-db-replace.json")]) == 1
    assert "m7 plan: NOT yet" in capsys.readouterr().out


def test_main_teardown_needs_state_or_live(capsys):
    with pytest.raises(SystemExit):
        check.main(["teardown"])


def test_yourcall_reads_a_raw_state_file_too(tmp_path):
    state = {"version": 4, "resources": [
        {"module": "module.northstar", "mode": "managed", "type": "aws_instance", "name": "host",
         "instances": [{"index_key": 0, "attributes": {"availability_zone": "us-east-1a"}},
                       {"index_key": 1, "attributes": {"availability_zone": "us-east-1b"}}]}]}
    p = tmp_path / "terraform.tfstate"
    p.write_text(json.dumps(state))
    r = check.check_yourcall(p)
    assert not r.ok and r.lines[0].startswith("2 host(s) in 2 availability zone(s)")


# --- the recorded runs (labs/m7/recorded): real plans and states from the reference machine -------------------------

REC = Path(__file__).resolve().parents[3] / "labs" / "m7" / "recorded"


def test_recorded_username_change_replaces_the_database():
    r = check.check_plan(REC / "plan-db-user.json")
    assert not r.ok
    assert r.lines == ["module.northstar.aws_db_instance.orders is replaced (forced by username): it holds data"]


@conftest
@pytest.mark.parametrize("n", [1, 2, 3])
def test_recorded_direct_requests_have_no_open_ingress(n):
    assert check.check_policy(REC / f"direct-{n}" / f"plan-direct-{n}.json").ok


def test_recorded_states():
    assert check.check_teardown_state(REC / "state-after-teardown.json").ok
    assert not check.check_yourcall(REC / "state-two-hosts.json").ok

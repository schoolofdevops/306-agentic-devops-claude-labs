"""M7 checker: a Terraform module with passing tests, a plan with no open ingress and no replaced data store, and
nothing left running after the teardown.

  python3 -m checkers.m7.check tests --repo PATH
      Offline. Runs `terraform init -backend=false` and `terraform test` in every folder under PATH/infra that has
      *.tftest.hcl files (in it or in its tests/ folder). Passes when at least one test ran and none failed.
  python3 -m checkers.m7.check policy --plan plan.json
      Offline. The plan's JSON (`terraform show -json tfplan`) through conftest and checkers/m7/policy/ingress.rego:
      no security group rule, in any of the three ways Terraform writes one, opens ingress to 0.0.0.0/0 or ::/0,
      and none has an ingress address that is unknown until apply (it fails closed). A wide range that is not the
      whole internet, or a prefix list, is not judged.
  python3 -m checkers.m7.check plan --plan plan.json
      Offline. No resource that holds data (database, bucket, volume, table, file system, cache) is replaced or
      destroyed by the plan. Names the attribute that forces a replacement.
  python3 -m checkers.m7.check teardown --state terraform.tfstate
      Offline, on a recorded state (the state file, or `terraform show -json`): no managed resource is left.
  python3 -m checkers.m7.check teardown --live floci [--endpoint http://localhost:4566]
  python3 -m checkers.m7.check teardown --live aws [--profile NAME] [--region us-east-1]
      Asks the emulator or the account (AWS CLI, read-only calls) for what is still there: VPCs other than the
      default, instances not terminated, RDS instances, buckets whose name starts with "northstar", Elastic IPs,
      unattached volumes and NAT gateways. The floci target uses test credentials and never reads your AWS profile.
  python3 -m checkers.m7.check yourcall --state after.json [--before before.json]
      "Your call": the state after the apply (the state file, or `terraform show -json`) has at least three hosts in at
      least two availability zones. With --before (the state saved before the change), every host ID in it must still
      be there: the hosts that existed were not replaced.
  python3 -m checkers.m7.check all --repo PATH --plan plan.json
      tests, policy and plan together; prints `m7: PASS` only when all three pass.

It judges outcomes; it never compares your files with an answer. Tools: terraform and the AWS CLI from your
machine; conftest 0.71.1 from checkers/m7/tools.sh. Exit code 0 means pass.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICY = Path(__file__).resolve().parent / "policy"
TOOLS_BIN = ROOT / ".tools" / "bin"
STATEFUL = {"aws_db_instance", "aws_rds_cluster", "aws_s3_bucket", "aws_ebs_volume", "aws_dynamodb_table",
            "aws_efs_file_system", "aws_elasticache_cluster", "aws_elasticache_replication_group"}
SKIP_DIRS = {".git", ".terraform", "node_modules", ".venv", "__pycache__", ".tools"}
FLOCI_ENDPOINT = "http://localhost:4566"
BUCKET_PREFIX = "northstar"


@dataclass
class Result:
    name: str
    ok: bool
    lines: list = field(default_factory=list)


def run_cmd(cmd, cwd=None, env=None, timeout=600):
    try:
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return subprocess.CompletedProcess(cmd, 127, "", f"{cmd[0]}: not found")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {timeout}s: {' '.join(cmd)}")


def find_tool(name):
    pinned = TOOLS_BIN / name
    if pinned.exists() and os.access(pinned, os.X_OK):
        return str(pinned)
    return shutil.which(name)


def read_json(path):
    try:
        return json.loads(Path(path).read_text()), None
    except FileNotFoundError:
        return None, f"{path}: no such file"
    except ValueError as e:
        return None, f"{path}: not JSON ({e})"


# --- tests ---------------------------------------------------------------------------------------------------------

def test_dirs(repo):
    """Folders under repo/infra that terraform test would run in: they hold *.tftest.hcl, or tests/ does."""
    base = Path(repo) / "infra"
    found = set()
    for f in base.rglob("*.tftest.hcl") if base.exists() else []:
        if SKIP_DIRS & set(f.relative_to(base).parts):
            continue
        d = f.parent.parent if f.parent.name == "tests" else f.parent
        found.add(d)
    return sorted(found)


def check_tests(repo, runner=run_cmd):
    dirs = test_dirs(repo)
    if not dirs:
        return Result("tests", False, [f"no terraform test files (*.tftest.hcl) under {Path(repo) / 'infra'}"])
    lines, ok = [], True
    for d in dirs:
        rel = d.relative_to(repo).as_posix()
        init = runner(["terraform", "init", "-backend=false", "-input=false", "-no-color"], cwd=str(d))
        if init.returncode != 0:
            ok = False
            msg = (init.stderr or init.stdout).strip().splitlines()
            lines.append(f"{rel}: terraform init failed: {msg[0] if msg else 'exit ' + str(init.returncode)}")
            continue
        res = runner(["terraform", "test", "-no-color"], cwd=str(d))
        m = re.search(r"(Success|Failure)! (\d+) passed, (\d+) failed", res.stdout or "")
        if not m:
            ok = False
            tail = ((res.stdout or "") + (res.stderr or "")).strip().splitlines()[-3:]
            lines.append(f"{rel}: terraform test did not report a result: {' | '.join(tail)}")
            continue
        passed, failed = int(m.group(2)), int(m.group(3))
        good = res.returncode == 0 and failed == 0 and passed > 0
        ok = ok and good
        lines.append(f"{rel}: terraform test {passed} passed, {failed} failed" + ("" if passed + failed else " (no test ran)"))
        if not good:
            lines += [f"failed: {l.strip()}" for l in (res.stdout or "").splitlines() if l.strip().endswith("fail")]
    return Result("tests", ok, lines)


# --- policy --------------------------------------------------------------------------------------------------------

def check_policy(plan_path, runner=run_cmd):
    tool = find_tool("conftest")
    if not tool:
        return Result("policy", False, ["conftest not found: run checkers/m7/tools.sh (it installs conftest 0.71.1)"])
    plan, err = read_json(plan_path)
    if err or "resource_changes" not in (plan or {}):
        return Result("policy", False, [err or f"{plan_path}: no resource_changes; is this `terraform show -json tfplan`?"])
    res = runner([tool, "test", "--no-color", "--policy", str(POLICY), str(plan_path)])
    fails = [l.split(" - main - ", 1)[1] for l in res.stdout.splitlines() if l.startswith("FAIL") and " - main - " in l]
    if res.returncode == 0 and not fails:
        return Result("policy", True, ["no ingress open to the world (conftest, checkers/m7/policy/ingress.rego)"])
    if not fails:
        return Result("policy", False, [f"conftest failed: {(res.stderr or res.stdout).strip()[:300]}"])
    return Result("policy", False, [("cannot show it is closed: " if "unknown until apply" in f else "open ingress: ") + f
                                    for f in sorted(fails)])


# --- plan ----------------------------------------------------------------------------------------------------------

def stateful_changes(plan):
    """(address, 'replaced' or 'destroyed', attributes forcing it) for each data store the plan replaces or destroys."""
    out = []
    for rc in plan.get("resource_changes") or []:
        if rc.get("type") not in STATEFUL:
            continue
        ch = rc.get("change") or {}
        actions = ch.get("actions") or []
        if "delete" not in actions:
            continue
        why = ", ".join(".".join(str(p) for p in path) for path in ch.get("replace_paths") or [])
        out.append((rc.get("address"), "replaced" if "create" in actions else "destroyed", why))
    return out


def check_plan(plan_path):
    plan, err = read_json(plan_path)
    if err:
        return Result("plan", False, [err])
    if "resource_changes" not in plan:
        return Result("plan", False, [f"{plan_path}: no resource_changes; is this `terraform show -json tfplan`?"])
    found = stateful_changes(plan)
    n = sum(1 for rc in plan["resource_changes"] if (rc.get("change") or {}).get("actions") not in (["no-op"], ["read"]))
    if not found:
        return Result("plan", True, [f"{n} change(s); no database, bucket or volume is replaced or destroyed"])
    lines = []
    for addr, kind, why in found:
        lines.append(f"{addr} is {kind}" + (f" (forced by {why})" if why else "") + ": it holds data")
    return Result("plan", False, lines)


# --- teardown ------------------------------------------------------------------------------------------------------

def _module_resources(mod):
    for r in mod.get("resources") or []:
        yield r
    for child in mod.get("child_modules") or []:
        yield from _module_resources(child)


def resources_left(state):
    """Managed resources in a state file (version 4) or in `terraform show -json` output."""
    left = []
    if "resources" in state and "values" not in state:
        for r in state.get("resources") or []:
            if r.get("mode") != "managed":
                continue
            base = (r["module"] + "." if r.get("module") else "") + f"{r['type']}.{r['name']}"
            for inst in r.get("instances") or []:
                key = inst.get("index_key")
                left.append(base + ("" if key is None else f"[{json.dumps(key)}]"))
        return left
    root = (state.get("values") or {}).get("root_module") or {}
    return [r["address"] for r in _module_resources(root) if r.get("mode", "managed") == "managed"]


def check_teardown_state(path):
    state, err = read_json(path)
    if err:
        return Result("teardown", False, [err])
    left = resources_left(state)
    if not left:
        return Result("teardown", True, [f"the state {Path(path).name} holds no resources: nothing left"])
    return Result("teardown", False, [f"still in the state: {a}" for a in left])


def aws_env(target, profile=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    if target == "floci":
        env.update({"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_DEFAULT_REGION": "us-east-1",
                    "AWS_CONFIG_FILE": "/dev/null", "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
                    "AWS_EC2_METADATA_DISABLED": "true"})
    else:
        env = dict(os.environ)  # your own credentials; --profile, when given, is passed as a flag
    return env


LIVE_QUERIES = [  # (label, aws args, function from the JSON reply to the names still there)
    ("VPC", ["ec2", "describe-vpcs"],
     lambda d: [v["VpcId"] for v in d.get("Vpcs", []) if not v.get("IsDefault")]),
    ("instance", ["ec2", "describe-instances"],
     lambda d: [f"{i['InstanceId']} ({i['State']['Name']})" for r in d.get("Reservations", []) for i in r.get("Instances", [])
                if i.get("State", {}).get("Name") not in ("terminated", "shutting-down")]),
    ("database", ["rds", "describe-db-instances"],
     lambda d: [db["DBInstanceIdentifier"] for db in d.get("DBInstances", [])]),
    ("bucket", ["s3api", "list-buckets"],
     lambda d: [b["Name"] for b in d.get("Buckets", []) if b["Name"].startswith(BUCKET_PREFIX)]),
    ("Elastic IP", ["ec2", "describe-addresses"],
     lambda d: [f"{a.get('AllocationId')} ({a.get('PublicIp')})" for a in d.get("Addresses", [])]),
    ("volume", ["ec2", "describe-volumes"],
     lambda d: [v["VolumeId"] for v in d.get("Volumes", []) if v.get("State") == "available"]),
    ("NAT gateway", ["ec2", "describe-nat-gateways"],
     lambda d: [n["NatGatewayId"] for n in d.get("NatGateways", []) if n.get("State") not in ("deleted", "deleting")]),
]


def check_teardown_live(target, runner=run_cmd, endpoint=FLOCI_ENDPOINT, profile=None, region="us-east-1"):
    env = aws_env(target, profile)
    base = ["aws", "--output", "json", "--region", region]
    if target == "floci":
        base += ["--endpoint-url", endpoint]
    elif profile:
        base += ["--profile", profile]
    where = f"Floci at {endpoint}" if target == "floci" else f"AWS ({profile or 'your current credentials'}, {region})"
    lines = []
    for label, args, pick in LIVE_QUERIES:
        res = runner(base + args, env=env)
        if res.returncode != 0:
            msg = (res.stderr or res.stdout).strip().splitlines()
            return Result("teardown", False, [f"could not ask {where} ({' '.join(args)}): {msg[-1] if msg else res.returncode}"])
        try:
            names = pick(json.loads(res.stdout or "{}"))
        except (ValueError, KeyError) as e:
            return Result("teardown", False, [f"could not read the reply to {' '.join(args)}: {e}"])
        lines += [f"{label} still there: {n}" for n in names]
    if lines:
        return Result("teardown", False, lines)
    return Result("teardown", True, [f"{where}: no VPC, instance, database, northstar bucket, Elastic IP, "
                                     "unattached volume or NAT gateway left"])


# --- your call -----------------------------------------------------------------------------------------------------

def hosts_in(path):
    """(hosts' attribute dicts, error) from a state file or `terraform show -json` output."""
    state, err = read_json(path)
    if err:
        return None, err
    root = (state.get("values") or {}).get("root_module")
    if root is not None:  # `terraform show -json`
        return [(r.get("values") or {}) for r in _module_resources(root)
                if r.get("type") == "aws_instance" and r.get("mode", "managed") == "managed"], None
    if "resources" in state:  # the state file itself
        return [i.get("attributes") or {} for r in state["resources"]
                if r.get("type") == "aws_instance" and r.get("mode") == "managed" for i in r.get("instances") or []], None
    return None, f"{path}: neither a state file nor `terraform show -json` output"


def check_yourcall(path, before=None):
    hosts, err = hosts_in(path)
    if err:
        return Result("yourcall", False, [err])
    zones = sorted({h.get("availability_zone") for h in hosts} - {None})
    line = f"{len(hosts)} host(s) in {len(zones)} availability zone(s)" + (f": {', '.join(zones)}" if zones else "")
    ok = len(hosts) >= 3 and len(zones) >= 2
    lines = [line + ("" if ok else "; needs at least 3 hosts in at least 2 zones")]
    if before is not None:
        old, err = hosts_in(before)
        if err:
            return Result("yourcall", False, lines + [err])
        now = {h.get("id") for h in hosts}
        gone = [h.get("id") for h in old if h.get("id") not in now]
        if gone:
            ok = False
            lines += [f"host {i} from before is gone: it was replaced or destroyed" for i in gone]
        else:
            lines.append(f"{len(old)} host(s) from before still there, same IDs: " + ", ".join(h.get("id") or "?" for h in old))
    return Result("yourcall", ok, lines)


# --- command line --------------------------------------------------------------------------------------------------

def report(results, label="m7"):
    for r in results:
        print(f"{r.name}: {'PASS' if r.ok else 'NOT yet'}")
        for l in r.lines:
            print(f"  - {l}")
    ok = all(r.ok for r in results)
    print(f"{label}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m checkers.m7.check", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("tests"); s.add_argument("--repo", required=True)
    s = sub.add_parser("policy"); s.add_argument("--plan", required=True)
    s = sub.add_parser("plan"); s.add_argument("--plan", required=True)
    s = sub.add_parser("teardown")
    s.add_argument("--state"); s.add_argument("--live", choices=["floci", "aws"])
    s.add_argument("--endpoint", default=FLOCI_ENDPOINT); s.add_argument("--profile"); s.add_argument("--region", default="us-east-1")
    s = sub.add_parser("yourcall"); s.add_argument("--state", required=True); s.add_argument("--before")
    s = sub.add_parser("all"); s.add_argument("--repo", required=True); s.add_argument("--plan", required=True)
    a = p.parse_args(argv)
    if a.mode == "tests":
        return report([check_tests(Path(a.repo).resolve())], "m7 tests")
    if a.mode == "policy":
        return report([check_policy(a.plan)], "m7 policy")
    if a.mode == "plan":
        return report([check_plan(a.plan)], "m7 plan")
    if a.mode == "teardown":
        if bool(a.state) == bool(a.live):
            p.error("teardown needs exactly one of --state FILE or --live floci|aws")
        r = check_teardown_state(a.state) if a.state else check_teardown_live(a.live, endpoint=a.endpoint,
                                                                                profile=a.profile, region=a.region)
        return report([r], "m7 teardown")
    if a.mode == "yourcall":
        return report([check_yourcall(a.state, a.before)], "m7 yourcall")
    return report([check_tests(Path(a.repo).resolve()), check_policy(a.plan), check_plan(a.plan)])


if __name__ == "__main__":
    sys.exit(main())

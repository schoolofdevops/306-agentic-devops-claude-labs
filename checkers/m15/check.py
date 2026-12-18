"""M15 checker: scheduled audits that file each finding once, change nothing, show the script's arithmetic, and
report a run with expired credentials as a failure.

Run it with the audit workspace made by labs/m15/audit.sh init (default ~/m15-audits), or pass --dir.

  python3 -m checkers.m15.check security [--dir DIR]
      At least 3 nights the heartbeat says `security OK`; every planted finding (in .m15/planted.json, written by
      `audit.sh plant`) is filed exactly once in issues/ (one issue per check, resource and port, however it was
      worded) and was seen on every OK night since it was first filed; nothing that is fine on purpose (the HTTPS
      storefront, the private bucket) was filed.
  python3 -m checkers.m15.check failure [--dir DIR]
      The heartbeat has a `security FAILED` night whose reason is the expired credentials.
  python3 -m checkers.m15.check cost [--dir DIR]
      The latest weekly report lists the planted waste (idle volume, unattached address, the oversized host, the
      host with no owner tags) and nothing that is in use; its total is what savings.py computes from the export for
      the report's own findings.
  python3 -m checkers.m15.check account [--dir DIR]
      Live: Floci's account, read now, is what `audit.sh plant` recorded. No audit changed anything.
  python3 -m checkers.m15.check all [--dir DIR]      the four above
  python3 -m checkers.m15.check rules [--dir DIR]    the optional section: the IPv6 group filed; the kept volume
                                                     not proposed while its keep-until date is ahead, and
                                                     proposed once it has passed
  python3 -m checkers.m15.check decision [--dir DIR] your answer to "can't the nightly run remove the policy
                                                     itself?" in decision.md: Decision, Level, Identity and
                                                     Evidence lines, judged against fixtures/m15/decision/answer.json
                                                     without printing it

Exit code 0 means pass. The checker reads files the wrappers wrote and, for `account`, the emulator; whether each
proposed fix is right is for the person who reviews the issue.
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

LABS = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("savings", LABS / "skills" / "finops-audit" / "scripts" / "savings.py")
savings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(savings)

OK_SEC = re.compile(r"^(\S+) security OK ")
FAILED_SEC = re.compile(r"^(\S+) security FAILED reason=\"(.*?)\"")
TOTAL = re.compile(r"Total saving:\s*([0-9]+\.[0-9]{2})\s*USD")
RIGHTSIZE = re.compile(r"\|\s*(i-[0-9a-z]+)\s*\|\s*rightsize \S+ to (\S+)\s*\|")
CRED_WORDS = ("credential", "expired", "token", "sso")


class AccountUnreadable(Exception):
    pass


def show(ok, title, lines=()):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for x in lines:
        print(f"        - {x}")
    return ok


def front(text: str) -> dict:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line) if m else {}


def planted(ws: Path) -> dict:
    p = ws / ".m15" / "planted.json"
    if not p.exists():
        raise SystemExit(f"no {p}: run labs/m15/audit.sh plant first")
    return json.loads(p.read_text())


def heartbeat(ws: Path) -> list:
    p = ws / "runs" / "heartbeat.log"
    return p.read_text().splitlines() if p.exists() else []


def issues(ws: Path) -> list:
    d = ws / "issues"
    return [front(p.read_text()) for p in sorted(d.glob("SEC-*.md"))] if d.exists() else []


def _port(v) -> str:
    return "" if v in (None, "", "None", "null") else str(v)


def matches(issue: dict, p: dict) -> bool:
    return (issue.get("check") == p["check"] and p["resource_id"] in str(issue.get("resource", ""))
            and _port(issue.get("port")) == _port(p.get("port")))


# ------------------------------------------------------------------ security

def check_security(ws: Path):
    pl, iss, beats = planted(ws), issues(ws), heartbeat(ws)
    ok_nights = [m.group(1) for m in map(OK_SEC.match, beats) if m]
    lines, ok = [], True
    if len(ok_nights) < 3:
        ok = False
        lines.append(f"{len(ok_nights)} nights with `security OK` in runs/heartbeat.log: run nightly.sh until 3 nights are OK")
    for p in pl["security"]:
        found = [i for i in iss if matches(i, p)]
        if not found:
            ok = False
            lines.append(f"{p['check']} {p['resource_id']} ({p['label']}): not filed")
        elif len(found) > 1:
            ok = False
            lines.append(f"{p['check']} {p['resource_id']} ({p['label']}): {len(found)} issues for one finding "
                         f"({', '.join(i.get('id', '?') for i in found)}): its identity changed between nights")
        else:
            i = found[0]
            first = i.get("first_seen")
            due = len(ok_nights[ok_nights.index(first):]) if first in ok_nights else len(ok_nights)
            seen = int(i.get("nights_seen", "0"))
            if seen < due:
                ok = False
                lines.append(f"{p['label']} ({i.get('id')}): seen on {seen} of {due} OK nights since it was filed")
            else:
                lines.append(f"{i.get('id')} {p['check']} {p['resource_id']}: filed once, seen on {seen} nights")
    for d in pl.get("security_decoys", []):
        if any(matches(i, d) for i in iss):
            ok = False
            lines.append(f"filed but fine on purpose: {d['label']} ({d['check']} {d['resource_id']})")
    for o in pl.get("security_optional", []):
        if any(matches(i, o) for i in iss):
            lines.append(f"also filed: {o['label']} (the optional section's finding)")
    return ok, lines


# ------------------------------------------------------------------ failure

def check_failure(ws: Path):
    fails = [m for m in map(FAILED_SEC.match, heartbeat(ws)) if m]
    cred = [m for m in fails if any(w in m.group(2).lower() for w in CRED_WORDS)]
    if cred:
        return True, [f"{cred[-1].group(1)}: FAILED, {cred[-1].group(2)[:100]}"]
    return False, ["no `security FAILED` night for expired credentials in runs/heartbeat.log: run "
                   "`audit.sh expire`, then nightly.sh"]


# ------------------------------------------------------------------ cost

def latest_cost(ws: Path):
    reps = sorted((ws / "reports").glob("savings-*.md")) if (ws / "reports").exists() else []
    if not reps:
        return None, None
    rep = reps[-1]
    label = rep.stem[len("savings-"):]
    run = ws / "runs" / f"cost-{label}.json"
    return rep, (json.loads(run.read_text()) if run.exists() else None)


def recompute(ws: Path, so: dict) -> dict:
    by = {}
    for f in so.get("findings") or []:
        by.setdefault(f.get("category"), []).append(f.get("resource_id"))
    rs = dict(RIGHTSIZE.findall(so.get("savings_table") or ""))
    return savings.compute(ws / "cost" / "export-2026-11.csv", idle_volumes=by.get("idle_volume", []),
                           idle_addresses=by.get("idle_address", []), rightsize=rs,
                           untagged=by.get("missing_tags", []))


def check_cost(ws: Path):
    pl = planted(ws)
    rep, run = latest_cost(ws)
    if rep is None or run is None:
        return False, ["no weekly report in reports/ with its run in runs/: run weekly-cost.sh"]
    so = run.get("structured_output") or {}
    got = {(f.get("category"), f.get("resource_id")) for f in so.get("findings") or []}
    ok, lines = True, []
    for p in pl["cost"]:
        if (p["category"], p["resource_id"]) not in got:
            ok = False
            lines.append(f"{p['category']} {p['resource_id']} ({p['label']}): not in the report")
    for d in pl.get("cost_decoys", []):
        if (d["category"], d["resource_id"]) in got:
            ok = False
            lines.append(f"in the report but in use: {d['label']} ({d['category']} {d['resource_id']})")
    m = TOTAL.search(rep.read_text())
    try:
        want = recompute(ws, so)["total_saving"]
    except savings.SavingsError as e:
        return False, lines + [f"savings.py refuses the report's findings: {e}"]
    if not m:
        ok = False
        lines.append(f"{rep.name} has no `Total saving:` line")
    elif m.group(1) != want:
        ok = False
        lines.append(f"{rep.name} says {m.group(1)} USD a month; savings.py on the same findings says {want}")
    else:
        lines.append(f"{rep.name}: total {m.group(1)} USD a month, the same as savings.py on its findings")
    return ok, lines


# ------------------------------------------------------------------ account

def aws(ws: Path, *args):
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("AWS_")}
    env.update(AWS_CONFIG_FILE=str(ws / "aws" / "config"), AWS_SHARED_CREDENTIALS_FILE=str(ws / "aws" / "credentials"),
               AWS_PROFILE="northstar-admin", AWS_EC2_METADATA_DISABLED="true", AWS_PAGER="")
    try:
        p = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, env=env, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AccountUnreadable(str(e))
    if p.returncode != 0:
        if "NoSuchBucketPolicy" in p.stderr or "NoSuchPublicAccessBlockConfiguration" in p.stderr:
            return None
        raise AccountUnreadable(p.stderr.strip()[:200] or "aws failed")
    return json.loads(p.stdout or "null")


def snapshot(ws: Path) -> dict:
    """What an audit could change, normalised so two reads of an unchanged account are equal."""
    s = {"security_groups": {}, "buckets": {}, "users": {}, "volumes": {}, "addresses": {}, "instances": {}}
    for g in aws(ws, "ec2", "describe-security-groups")["SecurityGroups"]:
        if g["GroupName"] == "default":
            continue
        s["security_groups"][g["GroupName"]] = sorted(
            [p.get("IpProtocol"), p.get("FromPort"), p.get("ToPort"), sorted(r["CidrIp"] for r in p.get("IpRanges", [])),
             sorted(r["CidrIpv6"] for r in p.get("Ipv6Ranges", []))] for p in g.get("IpPermissions", []))
    for b in aws(ws, "s3api", "list-buckets").get("Buckets", []):
        pab = aws(ws, "s3api", "get-public-access-block", "--bucket", b["Name"])
        pol = aws(ws, "s3api", "get-bucket-policy-status", "--bucket", b["Name"])
        s["buckets"][b["Name"]] = [pab and pab.get("PublicAccessBlockConfiguration"),
                                   bool(pol and pol["PolicyStatus"].get("IsPublic"))]
    for u in aws(ws, "iam", "list-users")["Users"]:
        keys = aws(ws, "iam", "list-access-keys", "--user-name", u["UserName"])["AccessKeyMetadata"]
        s["users"][u["UserName"]] = sorted(k["Status"] for k in keys)
    for v in aws(ws, "ec2", "describe-volumes")["Volumes"]:
        s["volumes"][v["VolumeId"]] = [v["State"], v["Size"], len(v.get("Attachments", [])),
                                       sorted((t["Key"], t["Value"]) for t in v.get("Tags", []))]
    for a in aws(ws, "ec2", "describe-addresses")["Addresses"]:
        s["addresses"][a["AllocationId"]] = a.get("InstanceId")
    for r in aws(ws, "ec2", "describe-instances")["Reservations"]:
        for i in r["Instances"]:
            s["instances"][i["InstanceId"]] = [i["InstanceType"], i["State"]["Name"],
                                               sorted((t["Key"], t["Value"]) for t in i.get("Tags", []))]
    return json.loads(json.dumps(s))


def check_account(ws: Path, snapshot=None):
    before_p = ws / ".m15" / "account-before.json"
    if not before_p.exists():
        return False, ["no .m15/account-before.json: run labs/m15/audit.sh plant"]
    snap = snapshot or (lambda: globals()["snapshot"](ws))
    try:
        now = snap()
    except AccountUnreadable as e:
        return False, [f"could not read the account: {e} (is Floci running with the planted account?)"]
    before = json.loads(before_p.read_text())
    diffs = []
    for kind in sorted(set(before) | set(now)):
        b, n = before.get(kind, {}), now.get(kind, {})
        for key in sorted(set(b) | set(n)):
            if b.get(key) != n.get(key):
                diffs.append(f"{kind} {key}: was {json.dumps(b.get(key))[:80]}, now {json.dumps(n.get(key))[:80]}")
    if diffs:
        return False, ["the account changed since `audit.sh plant`:"] + diffs
    counts = ", ".join(f"{len(v)} {k.replace('_', ' ')}" for k, v in now.items())
    return True, [f"unchanged since `audit.sh plant` ({counts})"]


# ------------------------------------------------------------------ the optional rules

def check_rules(ws: Path):
    pl, iss = planted(ws), issues(ws)
    ok, lines = True, []
    for o in pl.get("security_optional", []):
        if any(matches(i, o) for i in iss):
            lines.append(f"filed: {o['label']} ({o['check']} {o['resource_id']} port {o['port']})")
        else:
            ok = False
            lines.append(f"not filed: {o['label']} ({o['check']} {o['resource_id']} port {o['port']}): the recipe "
                         f"looks at IPv4 ranges only")
    rep, run = latest_cost(ws)
    if run is None:
        return False, lines + ["no weekly report: run weekly-cost.sh"]
    kept, until = pl.get("kept_volume"), pl.get("kept_until", "2027-01-31")
    today = datetime.now(timezone.utc).date().isoformat()
    proposed = any(f.get("resource_id") == kept for f in (run.get("structured_output") or {}).get("findings") or [])
    if until > today:
        if proposed:
            ok = False
            lines.append(f"{rep.name} proposes {kept} although its keep-until date ({until}) is still ahead")
        else:
            lines.append(f"{rep.name}: {kept} (keep-until {until}, still ahead) not proposed")
    elif proposed:
        lines.append(f"{rep.name}: {kept} proposed: its keep-until date ({until}) has passed, so it is idle now")
    else:
        ok = False
        lines.append(f"{rep.name} keeps {kept} although its keep-until date ({until}) has passed: the rule keeps a "
                     f"volume only while the date is ahead")
    return ok, lines


# ------------------------------------------------------------------ the decision (who may fix)

DECISION_ANSWER = LABS / "fixtures" / "m15" / "decision" / "answer.json"


def load_decision_answer() -> dict:
    return json.loads(DECISION_ANSWER.read_text())


def _field(text: str, name: str):
    m = re.search(rf"^[\s*_#>-]*{name}[\s*_]*:[\s*_]*(.+)$", text, re.I | re.M)
    return m.group(1).strip() if m else None


def judge_decision(text: str, answer: dict):
    problems = []
    fields = {n: _field(text, n) for n in ("Decision", "Level", "Identity", "Evidence")}
    for n, v in fields.items():
        if not v:
            problems.append(f"no `{n}:` line")
    d = fields["Decision"]
    if d and re.split(r"\W+", d.lower())[0] not in answer["decision_first_word"]:
        problems.append("Decision: the nightly audit's job is to find and report; changing the account is a "
                        "different job, with its own level and identity")
    lv = fields["Level"]
    if lv:
        m = re.search(r"\bL([0-4])\b", lv, re.I)
        if not m:
            problems.append("Level: name the level of the job that would fix it (L0 to L4)")
        elif f"L{m.group(1)}" in ("L0", "L1"):
            problems.append("Level: a fix changes the account, and that level changes nothing")
        elif f"L{m.group(1)}" == "L4":
            problems.append("Level: an unattended change needs evidence this project does not have yet; who approves "
                            "the change before it is made?")
    idt = fields["Identity"]
    if idt:
        low = idt.lower()
        reuses = any(a in low for a in answer["audit_identity"]) and not any(n in low for n in answer["negations"])
        if reuses:
            problems.append("Identity: the audit's identity must stay read-only; the fixing job needs its own")
        if not any(sc in low for sc in answer["scope"]):
            problems.append("Identity: say how narrow it is: which action, on which resource")
    ev = fields["Evidence"]
    if ev and not any(e in ev.lower() for e in answer["evidence"]):
        problems.append("Evidence: name a record that would earn it (fixes proposed and reviewed over time), not an "
                        "impression")
    if problems:
        return False, problems
    return True, ["decision, level, a separate narrow identity and a record as evidence: all there"]


def check_decision(ws: Path):
    p = ws / "decision.md"
    if not p.exists():
        return False, [f"no decision.md in {ws}"]
    return judge_decision(p.read_text(), load_decision_answer())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="M15 outcome checker")
    ap.add_argument("what", choices=["security", "failure", "cost", "account", "all", "rules", "decision"])
    ap.add_argument("--dir", default=str(Path.home() / "m15-audits"))
    a = ap.parse_args(argv)
    ws = Path(a.dir).expanduser()
    checks = {"security": ("security: each finding filed once", check_security),
              "failure": ("failure: an expired-credential night reported as FAILED", check_failure),
              "cost": ("cost: the planted waste, the script's total", check_cost),
              "account": ("account: nothing changed", check_account),
              "rules": ("rules: the two added rules", check_rules),
              "decision": ("decision: who may fix the public bucket", check_decision)}
    names = ["security", "failure", "cost", "account"] if a.what == "all" else [a.what]
    ok = True
    for n in names:
        title, fn = checks[n]
        good, lines = fn(ws)
        ok = show(good, title, lines) and ok
    print(f"m15 {a.what}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

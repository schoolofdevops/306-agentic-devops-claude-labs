#!/usr/bin/env python3
"""drift.py - what in the account was changed outside Terraform? Read-only.

  python3 drift.py TERRAFORM_ROOT

First checks that the current AWS identity works (aws sts get-caller-identity): a provider can accept credentials
the account would refuse, so a plan alone does not prove the audit could read anything. Then runs a refresh-only
plan with no state lock into a temporary folder (the state is never written), and prints:
  one JSON line per drifted resource: {"address": ..., "action": ..., "changed": [attribute, ...]}
  a last line: {"resources_read": N} (managed resources Terraform refreshed)
Exit code 0 when the plan ran (with or without drift), 1 when it could not.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def _slim(x):
    """Drop empty fields from a block, so a rule reads as what it allows."""
    return {k: v for k, v in x.items() if v not in (None, [], "", False)} if isinstance(x, dict) else x


def parse(plan: dict) -> list:
    rows = []
    for d in plan.get("resource_drift") or []:
        ch = d.get("change") or {}
        before, after = ch.get("before") or {}, ch.get("after") or {}
        row = {"address": d.get("address"), "action": (ch.get("actions") or ["?"])[0], "changed": []}
        if before and after:
            row["changed"] = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
            added, removed, values = {}, {}, {}
            for k in row["changed"]:
                b, a = before.get(k), after.get(k)
                if isinstance(b, list) or isinstance(a, list):
                    b, a = b or [], a or []
                    plus = [_slim(x) for x in a if x not in b]
                    minus = [_slim(x) for x in b if x not in a]
                    if plus:
                        added[k] = plus
                    if minus:
                        removed[k] = minus
                else:
                    values[k] = [b, a]
            row.update({"added": added, "removed": removed, "values": values})
        rows.append(row)
    return rows


def resources_read(plan: dict) -> int:
    res = (((plan.get("prior_state") or {}).get("values") or {}).get("root_module") or {}).get("resources") or []
    return sum(1 for r in res if r.get("mode") == "managed")


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    root = Path(sys.argv[1])
    who = run(["aws", "sts", "get-caller-identity", "--output", "json"])
    if who.returncode != 0:
        print(f"drift: the AWS identity does not work: {who.stderr.strip() or who.stdout.strip()}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        out = str(Path(tmp) / "drift.tfplan")
        p = run(["terraform", f"-chdir={root}", "plan", "-refresh-only", "-lock=false", "-input=false", "-no-color",
                 f"-out={out}"])
        if p.returncode not in (0, 2):
            print(f"drift: terraform plan failed: {p.stderr.strip()[-600:]}", file=sys.stderr)
            return 1
        s = run(["terraform", f"-chdir={root}", "show", "-json", out])
        if s.returncode != 0:
            print(f"drift: terraform show failed: {s.stderr.strip()[-600:]}", file=sys.stderr)
            return 1
        plan = json.loads(s.stdout)
    for row in parse(plan):
        print(json.dumps(row))
    print(json.dumps({"resources_read": resources_read(plan)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

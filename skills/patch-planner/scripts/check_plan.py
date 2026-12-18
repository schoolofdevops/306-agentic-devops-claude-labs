#!/usr/bin/env python3
"""check_plan.py - does this maintenance window plan and playbook follow the house rules?

  check_plan.py fleet/plan.md fleet/patch.yml

The plan: the sections Updates, Order, Health check, Stop rule, Rollback and Held back, none empty.
The playbook, for every play that installs packages:
  - one host first: `serial` whose first batch is exactly one host (no serial means all hosts at once);
  - stop on the first failure: `max_fail_percentage: 0` or `any_errors_fatal: true`;
  - a health check after the update (the uri module, or curl or wget in a command) that retries;
  - pinned versions: `package=version` names, never `upgrade:` (which installs whatever is newest);
  - `ansible-playbook --syntax-check` passes, when Ansible is installed.
It judges the form, not whether the plan is right for your fleet: the person still reviews it.
Exit code 0 means PASS. Needs PyYAML; without it, the script runs itself again with Ansible's Python.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECTIONS = ["Updates", "Order", "Health check", "Stop rule", "Rollback", "Held back"]
INSTALL_MODULES = {"apt", "ansible.builtin.apt", "package", "ansible.builtin.package", "ansible.legacy.apt"}
HEALTH_MODULES = {"uri", "ansible.builtin.uri", "ansible.legacy.uri"}
COMMANDS = {"command", "shell", "ansible.builtin.command", "ansible.builtin.shell", "raw", "ansible.builtin.raw"}
INSTALL_CMD = re.compile(r"\b(apt-get|apt)\s+(-\S+\s+)*(install|upgrade|dist-upgrade|full-upgrade)\b|\bdpkg\s+-i\b")
HEALTH_CMD = re.compile(r"\b(curl|wget)\b")
VAR = re.compile(r"^\{\{\s*(\w+)\s*\}\}$")


# ---------------------------------------------------------------- the plan

def check_plan_text(text):
    found, current = {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1).strip().lower()
            found[current] = []
        elif current is not None:
            found[current].append(line)
    problems = []
    for s in SECTIONS:
        body = next((v for k, v in found.items() if k.startswith(s.lower())), None)
        if body is None:
            problems.append(f"plan: no '## {s}' section")
        elif not "".join(body).strip():
            problems.append(f"plan: '## {s}' is empty")
    left = sorted(set(re.findall(r"<[a-z][^<>|`]{1,40}>", text)))
    if left:
        problems.append("plan: template placeholders still in it: " + ", ".join(left[:5]))
    return problems


# ---------------------------------------------------------------- the playbook

def tasks_of(items):
    for t in items or []:
        if not isinstance(t, dict):
            continue
        if any(k in t for k in ("block", "rescue", "always")):
            for k in ("block", "rescue", "always"):
                yield from tasks_of(t.get(k))
        else:
            yield t


def module(task):
    for k, v in task.items():
        if k in INSTALL_MODULES | HEALTH_MODULES | COMMANDS:
            return k, v
    return None, None


def is_install(task):
    name, args = module(task)
    if name in INSTALL_MODULES:
        return isinstance(args, dict) and (args.get("state") != "absent")
    if name in COMMANDS:
        cmd = args if isinstance(args, str) else (args or {}).get("cmd", "") if isinstance(args, dict) else ""
        return bool(INSTALL_CMD.search(str(cmd)))
    return False


def is_health(task):
    name, args = module(task)
    if name in HEALTH_MODULES:
        return True
    if name in COMMANDS:
        cmd = args if isinstance(args, str) else (args or {}).get("cmd", "") if isinstance(args, dict) else ""
        return bool(HEALTH_CMD.search(str(cmd)))
    return False


def first_batch(serial):
    if isinstance(serial, list):
        serial = serial[0] if serial else None
    if isinstance(serial, int):
        return serial
    if isinstance(serial, str) and serial.strip().isdigit():
        return int(serial)
    return serial


def names_of(args, play_vars):
    n = args.get("name", args.get("pkg"))
    if isinstance(n, str):
        m = VAR.match(n.strip())
        if m:
            n = play_vars.get(m.group(1), n)
    if isinstance(n, str):
        n = [x.strip() for x in n.split(",")]
    return [str(x) for x in (n or [])]


def check_plays(plays):
    problems = []
    for i, play in enumerate(plays or [], 1):
        if not isinstance(play, dict):
            continue
        label = f"play {i} ({play.get('name') or play.get('hosts')})"
        tasks = list(tasks_of(play.get("tasks"))) + list(tasks_of(play.get("post_tasks")))
        installs = [j for j, t in enumerate(tasks) if is_install(t)]
        if not installs:
            continue
        serial = play.get("serial")
        if serial is None:
            problems.append(f"{label}: no serial, so it patches all hosts at once; set serial: 1")
        elif first_batch(serial) != 1:
            problems.append(f"{label}: the first batch must be exactly one host (serial: {serial!r})")
        if play.get("max_fail_percentage") != 0 and play.get("any_errors_fatal") is not True:
            problems.append(f"{label}: nothing stops the window on the first failure; set max_fail_percentage: 0")
        after = [t for t in tasks[installs[-1] + 1:] if is_health(t)]
        if not after:
            problems.append(f"{label}: no health check after the update (uri, or curl in a command)")
        elif not any("retries" in t and "until" in t for t in after):
            problems.append(f"{label}: the health check has no retries (retries: and until:)")
        play_vars = play.get("vars") or {}
        for j in installs:
            name, args = module(tasks[j])
            if name not in INSTALL_MODULES:
                continue
            if args.get("upgrade") not in (None, False, "no"):
                problems.append(f"{label}: '{tasks[j].get('name', name)}' uses upgrade: {args.get('upgrade')}, "
                                "which installs whatever is newest; list pinned package=version names instead")
            unpinned = [n for n in names_of(args, play_vars) if "=" not in n]
            if unpinned:
                problems.append(f"{label}: not pinned to a reviewed version: {', '.join(unpinned)} (use package=version)")
    return problems


def syntax_check(playbook):
    exe = shutil.which("ansible-playbook")
    if not exe:
        return ["(ansible-playbook not found: syntax not checked)"], True
    r = subprocess.run([exe, "--syntax-check", "-i", "localhost,", str(playbook)], capture_output=True, text=True)
    if r.returncode == 0:
        return [], True
    last = (r.stderr.strip() or r.stdout.strip()).splitlines()[-3:]
    return ["syntax: " + " / ".join(last)], False


def load_yaml(path):
    try:
        import yaml
    except ImportError:
        exe = shutil.which("ansible-playbook")
        py = None
        if exe:
            real = Path(os.path.realpath(exe))
            for cand in (real.parent / "python3", real.parent / "python"):
                if cand.exists():
                    py = str(cand)
                    break
            if py is None:
                first = real.read_text(errors="ignore").splitlines()[0]
                if first.startswith("#!") and "python" in first:
                    py = first[2:].strip().split()[0]
        if py and os.environ.get("CHECK_PLAN_REEXEC") != "1" and Path(py).exists():
            os.environ["CHECK_PLAN_REEXEC"] = "1"
            os.execv(py, [py, __file__] + sys.argv[1:])
        sys.exit("check_plan.py needs PyYAML (it is part of Ansible: install ansible-core)")
    return yaml.safe_load(Path(path).read_text())


def main(argv):
    if len(argv) != 2:
        print(__doc__.split("\n\n")[1].strip())
        return 2
    plan, playbook = Path(argv[0]), Path(argv[1])
    problems, notes = [], []
    if plan.is_file():
        problems += check_plan_text(plan.read_text())
    else:
        problems.append(f"no plan at {plan}")
    if playbook.is_file():
        plays = load_yaml(playbook)
        problems += check_plays(plays if isinstance(plays, list) else [])
        extra, ok = syntax_check(playbook)
        (notes if ok else problems).extend(extra)
    else:
        problems.append(f"no playbook at {playbook}")
    if problems:
        print(f"FAIL  {plan} {playbook}")
        for p in problems + notes:
            print(f"  - {p}")
        return 1
    print(f"PASS  {plan} {playbook}: sections complete; one host first, stop on failure, health check with retries "
          "after the update, pinned versions" + ("" if not notes else "; " + "; ".join(notes)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

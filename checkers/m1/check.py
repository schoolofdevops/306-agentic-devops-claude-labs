"""M1 environment checker: is this machine ready for the course?

Three checks, each usable on its own:

  python3 -m checkers.m1.check tools      every course tool is installed and new enough
  python3 -m checkers.m1.check services   Northstar answers on localhost (orders-api, inventory-api, database path)
  python3 -m checkers.m1.check answer --fault db-password < answer.txt
                                          did Claude's answer name the planted fault?

With no sub-command it runs `tools` then `services`. It only reads: it never installs, starts or changes anything.
Exit code 0 means ready, 1 means not ready (the reason is printed).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

# The course's tool list (course.config.json lab.tools), in the same order. min = the oldest version this probe
# accepts (None: any version). It is a floor, not a tested version: the setup page lists the versions tested together.
# git 2.31: `claude plugin eval` needs it (COURSE-REFERENCE §7).
TOOLS = [
    {"name": "claude", "probe": "claude --version", "min": None},
    {"name": "docker", "probe": "docker version --format '{{.Client.Version}}'", "min": None},
    {"name": "git", "probe": "git --version", "min": "2.31"},
    {"name": "kubectl", "probe": "kubectl version --client -o json | jq -r '.clientVersion.gitVersion'", "min": None},
    {"name": "kind", "probe": "kind version", "min": None},
    {"name": "helm", "probe": "helm version --short", "min": "3.12"},
    {"name": "terraform", "probe": "terraform version -json | jq -r '.terraform_version'", "min": "1.5"},
    {"name": "jq", "probe": "jq --version", "min": None},
    {"name": "node", "probe": "node --version", "min": "18"},
    {"name": "python3", "probe": "python3 --version", "min": "3.11"},
    {"name": "gh", "probe": "gh --version", "min": None},
    {"name": "ansible", "probe": "ansible --version", "min": None},
    {"name": "aws", "probe": "aws --version", "min": None},
]

# Host ports: 8080 and 8081 unless ORDERS_API_PORT / INVENTORY_API_PORT say otherwise (docker-compose.yaml reads
# the same variables), for machines where another program already uses 8080.
PORT_VARS = {"orders-api": ("ORDERS_API_PORT", 8080), "inventory-api": ("INVENTORY_API_PORT", 8081)}


def port_of(service: str, env=None) -> int:
    var, default = PORT_VARS[service]
    return int((env if env is not None else os.environ).get(var) or default)


def service_urls(env=None) -> dict:
    o, i = port_of("orders-api", env), port_of("inventory-api", env)
    return {
        "orders-api /healthz": f"http://localhost:{o}/healthz",
        "inventory-api /healthz": f"http://localhost:{i}/healthz",
        "orders-api /api/v1/orders": f"http://localhost:{o}/api/v1/orders",
    }

# What a correct answer must contain for each fault validate.sh can plant: the service, and the cause.
FAULTS = {
    "db-password": {
        "service": [r"orders[- _]?api", r"orders service", r"\borders\b container"],
        "cause": [r"password", r"authenticat", r"credential"],
        "service_note": "the answer does not name orders-api as the broken service",
        "cause_note": "the answer does not say the database password (credential) is wrong",
    },
}

VERSION = re.compile(r"(\d+(?:\.\d+)*)")


def parse_version(text: str):
    """First dotted number on the first line, as a tuple of ints. None when there is none."""
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    m = VERSION.search(first)
    return tuple(int(p) for p in m.group(1).split(".")) if m else None


def meets_min(version: tuple, minimum: str) -> bool:
    want = tuple(int(p) for p in minimum.split("."))
    width = max(len(version), len(want))
    pad = lambda t: t + (0,) * (width - len(t))
    return pad(version) >= pad(want)


def judge_tool(tool: dict, found: bool, output: str) -> dict:
    row = {"name": tool["name"], "version": "-", "status": "OK", "ok": True, "note": ""}
    if not found:
        return dict(row, status="MISSING", ok=False, note="not on PATH; see the setup page")
    version = parse_version(output)
    if version is None:
        return dict(row, status="NO VERSION", ok=False, note=(output or "").strip().splitlines()[0][:60] if output.strip() else "probe printed nothing")
    row["version"] = ".".join(str(p) for p in version)
    if tool.get("min") and not meets_min(version, tool["min"]):
        return dict(row, status="TOO OLD", ok=False, note=f"need {tool['min']} or newer")
    return row


def judge_services(status: dict) -> tuple[bool, list[str]]:
    notes = []
    for name, code in status.items():
        if code is None:
            notes.append(f"{name}: no answer (is the container running?)")
        elif code != 200:
            notes.append(f"{name}: HTTP {code}, expected 200")
    return not notes, notes


def judge_identity(service: str, port: int, body):
    """Is the program answering on this port really the Northstar service? body = /api/v1/info text or None."""
    var = PORT_VARS[service][0]
    if body is None:
        return False, f"{service}: no answer on port {port} (is the container running?)"
    try:
        name = json.loads(body).get("service")
    except (ValueError, AttributeError):
        name = None
    if name == service:
        return True, ""
    return False, (f"port {port} answers, but not as {service}: another program uses that port. "
                   f"Stop it, or pick a free port: export {var}=<port>, then run validate.sh again")


def judge_answer(text: str, fault: str) -> tuple[bool, list[str]]:
    if fault not in FAULTS:
        raise ValueError(f"unknown fault: {fault}")
    rule, low, notes = FAULTS[fault], (text or "").lower(), []
    if not any(re.search(p, low) for p in rule["service"]):
        notes.append(rule["service_note"])
    if not any(re.search(p, low) for p in rule["cause"]):
        notes.append(rule["cause_note"])
    return not notes, notes


# --- the parts that touch the machine (not unit-tested; validate.sh runs them for real) -----------------------

def probe_tool(tool: dict) -> dict:
    if shutil.which(tool["name"]) is None:
        return judge_tool(tool, found=False, output="")
    run = subprocess.run(tool["probe"], shell=True, capture_output=True, text=True, timeout=60)
    return judge_tool(tool, found=True, output=run.stdout if run.stdout.strip() else run.stderr)


def http_body(url: str):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return None


def http_status(url: str):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError):
        return None


def cmd_tools() -> bool:
    rows = [probe_tool(t) for t in TOOLS]
    print(f"  {'tool':<11}{'version':<12}{'status':<12}note")
    for r in rows:
        print(f"  {r['name']:<11}{r['version']:<12}{r['status']:<12}{r['note']}")
    bad = [r["name"] for r in rows if not r["ok"]]
    print(f"tools: {len(rows) - len(bad)}/{len(rows)} ready" + (f"; fix: {', '.join(bad)}" if bad else ""))
    return not bad


def cmd_services() -> bool:
    for service in PORT_VARS:
        port = port_of(service)
        ok, note = judge_identity(service, port, http_body(f"http://localhost:{port}/api/v1/info"))
        if not ok:
            print(f"services: NOT ready\n  - {note}")
            return False
    status = {name: http_status(url) for name, url in service_urls().items()}
    for name, code in status.items():
        print(f"  {name:<28}{code if code is not None else 'no answer'}")
    ok, notes = judge_services(status)
    print("services: ready" if ok else "services: NOT ready\n" + "\n".join(f"  - {n}" for n in notes))
    return ok


def answer_message(ok: bool, notes: list) -> str:
    """The answer check looks for words, so it says so: it never judges the reasoning or the evidence."""
    if ok:
        return ("answer keyword check: passed (it names the service and the cause). "
                "A keyword check, not a judge: it does not check the reasoning or the evidence.")
    return ("answer keyword check: did not find the planted fault (a keyword check, not a judge of the reasoning)\n"
            + "\n".join(f"  - {n}" for n in notes))


def cmd_answer(fault: str) -> bool:
    ok, notes = judge_answer(sys.stdin.read(), fault)
    print(answer_message(ok, notes))
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m1.check", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("tools")
    sub.add_parser("services")
    a = sub.add_parser("answer")
    a.add_argument("--fault", required=True, choices=sorted(FAULTS))
    args = ap.parse_args(argv)
    if args.cmd == "tools":
        return 0 if cmd_tools() else 1
    if args.cmd == "services":
        return 0 if cmd_services() else 1
    if args.cmd == "answer":
        return 0 if cmd_answer(args.fault) else 1
    ok_tools = cmd_tools()
    ok_services = cmd_services()
    return 0 if ok_tools and ok_services else 1


if __name__ == "__main__":
    sys.exit(main())

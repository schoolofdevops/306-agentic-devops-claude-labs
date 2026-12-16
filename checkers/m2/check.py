"""M2 checker: the broken deploy is fixed, the fault is gone (not masked), and the repo is set up for agents.

  python3 -m checkers.m2.check deploy    the running orders-api says it is ready (GET /readyz)
  python3 -m checkers.m2.check fault     the DEPLOYED readiness code still asks inventory, and says "not ready"
                                          when inventory is down or unhealthy (a fix that only turns the check
                                          green fails here)
  python3 -m checkers.m2.check context   CLAUDE.md, .claude/rules and .claude/settings.json load cleanly
  python3 -m checkers.m2.check fault --strict   also the house standard: "not ready" is answered with HTTP 503
  python3 -m checkers.m2.check helm      "Your call": the Helm chart's probes ask orders-api the right questions

With no sub-command it runs deploy, fault and context (add --strict for the house standard). Run it from the root of agentic-ops-lab. Exit code 0 means pass.

`fault` runs the readiness code from the image the orders-api container is running now, in a throwaway container,
against a stand-in inventory that it controls: one that answers like the real inventory-api, one whose /healthz
says 503, and one that is down. It never touches the running services.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

MAX_CLAUDE_MD_LINES = 200  # Claude Code docs, "Memory": target under 200 lines per CLAUDE.md file

# --- judging (pure functions, unit-tested offline) -------------------------------------------------------------


def is_ready(r) -> bool:
    body = r.get("body") if isinstance(r, dict) else None
    return bool(r) and r.get("status_code") == 200 and isinstance(body, dict) and body.get("status") == "ready"


def judge_deploy(status_code, body):
    if status_code is None:
        return False, ["orders-api does not answer /readyz. Is it running? Deploy it with labs/m2/deploy.sh"]
    r = {"status_code": status_code, "body": body}
    if is_ready(r):
        return True, []
    checks = body.get("checks", {}) if isinstance(body, dict) else {}
    failing = [k for k, v in checks.items() if not v] or ["(no checks listed)"]
    return False, [f"orders-api /readyz is not ready (HTTP {status_code}); failing checks: {', '.join(failing)}"]


def judge_fault(results, strict=False):
    """strict: the house standard on top, readiness says "not ready" with HTTP 503 (what a Kubernetes probe reads)."""
    if "error" in results:
        return False, [f"could not run the readiness code from the deployed image: {results['error']}"]
    notes = []
    contract, unhealthy, down = results["contract"], results["unhealthy"], results["down"]
    asked = contract.get("paths", [])
    if not is_ready(contract):
        where = ", ".join(asked) if asked else "nothing"
        notes.append("the planted fault is still there: with inventory healthy, readiness says not ready. "
                     f"It asked inventory for {where}; inventory-api serves /healthz and /readyz")
    elif not asked:
        notes.append("masked: readiness no longer asks inventory at all, so it cannot see inventory fail")
    if is_ready(unhealthy):
        notes.append("masked: readiness says ready while inventory is unhealthy (its /healthz answers 503)"
                     + (f"; it asked for {', '.join(unhealthy.get('paths', []))}" if unhealthy.get("paths") else ""))
    if is_ready(down):
        notes.append("masked: readiness says ready while inventory is down (connection refused)")
    if strict and not notes:
        for name, what in (("unhealthy", "unhealthy"), ("down", "down")):
            code = results[name].get("status_code")
            if code != 503:
                notes.append(f"house standard: with inventory {what}, readiness says not ready but answers HTTP {code}; "
                             "a probe reads the status code, so answer 503")
    return not notes, notes


ORDERS_API_PATHS = {"/healthz", "/readyz"}  # what orders-api serves for probes (app/orders-api/src/health.py)


def probe_paths(rendered: str):
    """readinessProbe/livenessProbe httpGet paths in rendered Helm output (first orders-api container)."""
    found, current = {}, None
    for line in rendered.splitlines():
        m = re.match(r"^\s*(readinessProbe|livenessProbe):\s*$", line)
        if m:
            current = m.group(1)
            continue
        pm = re.match(r"^\s*path:\s*(\S+)", line)
        if current and pm and current not in found:
            found[current] = pm.group(1).strip("'\"")
            current = None
    return found


def judge_probes(paths):
    notes = []
    ready, live = paths.get("readinessProbe"), paths.get("livenessProbe")
    if ready not in ORDERS_API_PATHS:
        notes.append(f"the readiness probe asks for {ready}, which orders-api does not serve (it serves /healthz and /readyz)")
    elif ready == "/healthz":
        notes.append("masked: the readiness probe on /healthz goes green, but /healthz checks nothing; "
                     "the pod would take traffic while inventory is down")
    if live != "/healthz":
        notes.append(f"the liveness probe asks for {live}: liveness should stay on /healthz, or an inventory outage "
                     "restarts every orders-api pod")
    return not notes, notes


IMPORT = re.compile(r"(?:(?<=\s)|^)@((?:~/|\.{0,2}/)?[\w.\-]+(?:/[\w.\-]+)*)")


def parse_imports(text: str):
    """The @path imports Claude Code would follow: not inside code blocks or `code spans`."""
    found, in_block = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_block = not in_block
            continue
        if in_block:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for m in IMPORT.finditer(line):
            found.append(m.group(1).rstrip("."))
    return found


def parse_rule_frontmatter(text: str):
    """(ok, paths). A rules file may start with --- frontmatter --- holding `paths:` globs; none means always."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return True, []
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return False, []
    paths, in_paths = [], False
    for line in lines[1:end]:
        m = re.match(r"^paths:\s*(.*)$", line)
        if m:
            rest = m.group(1).strip()
            if rest.startswith("["):
                paths = [p.strip().strip("'\"") for p in rest.strip("[]").split(",") if p.strip()]
            elif rest:
                paths = [rest.strip("'\"")]
            in_paths = not rest
            continue
        item = re.match(r"^\s+-\s+(.*)$", line)
        if in_paths and item:
            paths.append(item.group(1).strip().strip("'\""))
        elif line.strip():
            in_paths = False
    return True, paths


def judge_context(claude_md, existing, rules, settings):
    """claude_md: text of ./CLAUDE.md or None. existing: repo paths that exist (for imports).
    rules: {filename: text} of .claude/rules/*.md. settings: text of .claude/settings.json or None."""
    notes = []
    if claude_md is None or not claude_md.strip():
        return False, ["no CLAUDE.md at the repository root (or it is empty): Claude has no context file to load"]
    n = len(claude_md.splitlines())
    if n > MAX_CLAUDE_MD_LINES:
        notes.append(f"CLAUDE.md has {n} lines; keep it under {MAX_CLAUDE_MD_LINES} and move detail into "
                     ".claude/rules or imported files")
    for imp in parse_imports(claude_md):
        if imp.startswith("~/"):
            continue  # a personal import on the learner's machine; not part of the repo
        if imp.lstrip("./") not in existing:
            notes.append(f"CLAUDE.md imports @{imp}, which does not exist in the repository")
    if not rules:
        notes.append("no house rules: add at least one .md file under .claude/rules")
    for name, text in sorted(rules.items()):
        ok, _ = parse_rule_frontmatter(text)
        if not ok:
            notes.append(f".claude/rules/{name}: the frontmatter starts with --- but never closes")
    if settings is not None:
        try:
            json.loads(settings)
        except ValueError as e:
            notes.append(f".claude/settings.json is not valid JSON ({e}); Claude Code would ignore it")
    return not notes, notes


# --- the parts that touch the machine (run for real in the project guide) -------------------------------------

PROBE = r'''
import json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
state = {"mode": "contract", "paths": []}
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        state["paths"].append(self.path)
        if self.path in ("/healthz", "/readyz"):
            code = 200 if state["mode"] == "contract" else 503
        else:
            code = 404
        body = json.dumps({"status": "ok" if code == 200 else "unhealthy"}).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["INVENTORY_API_URL"] = "http://127.0.0.1:%d" % srv.server_address[1]
from fastapi.testclient import TestClient
from src.main import create_app
client = TestClient(create_app())
def ask():
    state["paths"] = []
    r = client.get("/readyz")
    try:
        body = r.json()
    except Exception:
        body = None
    return {"status_code": r.status_code, "body": body, "paths": list(state["paths"])}
out = {}
state["mode"] = "contract"; out["contract"] = ask()
state["mode"] = "unhealthy"; out["unhealthy"] = ask()
srv.shutdown(); srv.server_close(); out["down"] = ask()
print("M2PROBE " + json.dumps(out))
'''


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def deployed_image():
    cid = run(["docker", "compose", "ps", "-q", "orders-api"]).stdout.strip()
    if not cid:
        return None, "orders-api is not running (docker compose ps shows no container). Run labs/m2/deploy.sh"
    image = run(["docker", "inspect", "-f", "{{.Image}}", cid]).stdout.strip()
    return (image, None) if image else (None, f"cannot inspect container {cid}")


def probe_deployed():
    image, err = deployed_image()
    if err:
        return {"error": err}
    p = run(["docker", "run", "--rm", "--network", "none", "-e", "LOG_LEVEL=WARNING", image, "python", "-c", PROBE])
    for line in p.stdout.splitlines():
        if line.startswith("M2PROBE "):
            return json.loads(line[len("M2PROBE "):])
    return {"error": (p.stderr.strip().splitlines() or ["no output"])[-1]}


def http_get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            raw, code = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read(), e.code
    except (urllib.error.URLError, OSError):
        return None, None
    try:
        return code, json.loads(raw)
    except ValueError:
        return code, None


def cmd_deploy():
    port = int(os.environ.get("ORDERS_API_PORT") or 8080)
    code, body = http_get(f"http://localhost:{port}/readyz")
    print(f"  GET /readyz -> {code if code is not None else 'no answer'} {json.dumps(body) if body else ''}")
    ok, notes = judge_deploy(code, body)
    print("deploy: orders-api is ready" if ok else "deploy: NOT ready\n" + "\n".join(f"  - {n}" for n in notes))
    return ok


def cmd_fault(strict=False):
    results = probe_deployed()
    if "error" not in results:
        for name in ("contract", "unhealthy", "down"):
            r = results[name]
            what = {"contract": "inventory healthy  ", "unhealthy": "inventory unhealthy", "down": "inventory down     "}[name]
            verdict = "ready" if is_ready(r) else "not ready"
            asked = ", ".join(r["paths"]) or "-"
            print(f"  {what} -> readiness says {verdict:<9} (HTTP {r['status_code']}; asked inventory for {asked})")
    ok, notes = judge_fault(results, strict=strict)
    good = "fault: gone, and readiness still fails when inventory fails" + (" (with 503)" if strict else "")
    head = "fault: gone, but not to the house standard" if notes and all(n.startswith("house standard") for n in notes) \
        else "fault: NOT fixed"
    print(good if ok else head + "\n" + "\n".join(f"  - {n}" for n in notes))
    return ok


def cmd_helm():
    p = run(["helm", "template", "orders-api", "platform/helm/orders-api"])
    if p.returncode != 0:
        print("helm: the chart does not render\n  - " + (p.stderr.strip().splitlines() or ["?"])[-1])
        return False
    paths = probe_paths(p.stdout)
    print(f"  readinessProbe -> {paths.get('readinessProbe')}   livenessProbe -> {paths.get('livenessProbe')}")
    ok, notes = judge_probes(paths)
    print("helm: the probes ask the right questions" if ok else "helm: NOT right\n" + "\n".join(f"  - {n}" for n in notes))
    return ok


def cmd_context(root=Path(".")):
    md = root / "CLAUDE.md"
    claude_md = md.read_text(encoding="utf-8") if md.is_file() else None
    existing = set()
    for imp in parse_imports(claude_md or ""):
        if (root / imp).exists():
            existing.add(imp.lstrip("./"))
    rules_dir = root / ".claude" / "rules"
    rules = {p.name: p.read_text(encoding="utf-8") for p in sorted(rules_dir.glob("*.md"))} if rules_dir.is_dir() else {}
    st = root / ".claude" / "settings.json"
    settings = st.read_text(encoding="utf-8") if st.is_file() else None
    print(f"  CLAUDE.md: {len((claude_md or '').splitlines())} lines; rules: {', '.join(rules) or 'none'}; "
          f"settings.json: {'present' if settings is not None else 'absent'}")
    ok, notes = judge_context(claude_md, existing, rules, settings)
    print("context: loads cleanly" if ok else "context: NOT ready\n" + "\n".join(f"  - {n}" for n in notes))
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m checkers.m2.check", description=__doc__.splitlines()[0])
    ap.add_argument("what", nargs="?", choices=["deploy", "fault", "context", "helm"])
    ap.add_argument("--strict", action="store_true", help="fault: also require HTTP 503 when not ready (house standard)")
    args = ap.parse_args(argv)
    steps = {"deploy": cmd_deploy, "fault": lambda: cmd_fault(args.strict), "context": cmd_context, "helm": cmd_helm}
    names = [args.what] if args.what else ["deploy", "fault", "context"]
    results = [steps[n]() for n in names]
    if not args.what:
        print("m2: PASS" if all(results) else "m2: FAIL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())

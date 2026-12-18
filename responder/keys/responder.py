"""Northstar's alert responder: a small web service that runs an agent when an alert fires.

Alertmanager posts to POST /alert. For each firing alert the responder opens an incident, collects the evidence, lets
the agent investigate, and then the service (not the agent) checks what changed:
  - a change only under deploy/ that passes the repository's tests is committed to the branch responder/INC-n and
    pushed: the remote records it as a pull request, and a person reviews and merges it;
  - anything else goes to a person with the evidence and the agent's report.
After a person merges the pull request, the service checks Prometheus every 15 s until the alert no longer fires,
then closes the incident and tells the chat (a resolved notification from Alertmanager closes it too).

Guardrails in this version: alert text is data (agent.py), a time limit per run, a kill switch (the file STOP in
the workspace, checked before and during every run), and changes only under deploy/.
One run per incident: an incident is identified by the alert's fingerprint. While one is open, a new
notification is recorded in its "duplicates" and starts no run; a resolved notification closes it.

Start it in the service terminal:   .venv/bin/python responder.py
Settings (environment): RESPONDER_AGENT stub|hang|obey|sdk (default stub), RUN_TIMEOUT_S (default 300),
RESPONDER_PORT (8090), RESPONDER_HOST (127.0.0.1), PROMETHEUS_URL, INVENTORY_URL, M16_HOME (the workspace).
"""
import asyncio
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agent as agents

HERE = Path(__file__).resolve().parent
ALLOWED = ("deploy/",)          # the only paths an agent's change may touch
RUNBOOK_FILE = "deploy/inventory-api.env"   # the runbook allows a change to this file ...
RUNBOOK_KEYS = {"FAULT_ENABLED"}            # ... and to this key in it, nothing else
RATIO = ('(sum(rate(inventory_api_requests_total{job="inventory-api",path=~"/api/.*",status=~"5.."}[1m])) or vector(0)) '
         '/ sum(rate(inventory_api_requests_total{job="inventory-api",path=~"/api/.*"}[1m]))')
THRESHOLD = 0.05                # the alert rule's line


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(text):
    print(f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {text}", flush=True)


class Responder:
    def __init__(self, home, agent, run_timeout=300, prometheus="http://127.0.0.1:9090",
                 inventory="http://127.0.0.1:8081", log=log):
        self.home = Path(home)
        self.agent = agent
        self.run_timeout = run_timeout
        self.prometheus = prometheus.rstrip("/")
        self.inventory = inventory.rstrip("/")
        self.log = log
        self.state = self.home / "responder" / "state" / "incidents"
        self.work = self.home / "responder" / "work"
        self.chat = self.home / "chat" / "ops.log"
        self.stop_file = self.home / "STOP"
        self.remote = self.home / "remote.git"
        self.pulls = self.home / "pulls"
        self.state.mkdir(parents=True, exist_ok=True)
        self.chat.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.queue = queue.Queue()

    # --- incident records: one JSON file per incident in state/incidents/ ----------------------------------------

    def load(self, inc_id):
        return json.loads((self.state / f"{inc_id}.json").read_text())

    def save(self, rec):
        """Write the record. The webhook thread may have written the same record while a run held its copy: keep the
        duplicates, timeline entries and resolution it added."""
        with self.lock:
            path = self.state / f"{rec['id']}.json"
            if path.is_file():
                disk = json.loads(path.read_text())
                if len(disk.get("duplicates") or []) > len(rec.get("duplicates") or []):
                    rec["duplicates"] = disk["duplicates"]
                if disk.get("resolved_at") and not rec.get("resolved_at"):
                    rec["status"], rec["resolved_at"] = disk["status"], disk["resolved_at"]
                rec["timeline"] = sorted({tuple(t) for t in disk["timeline"] + rec["timeline"]})
                rec["timeline"] = [list(t) for t in rec["timeline"]]
            path.write_text(json.dumps(rec, indent=2) + "\n")

    def incidents(self):
        recs = [json.loads(p.read_text()) for p in self.state.glob("INC-*.json")]
        return sorted(recs, key=lambda r: int(r["id"].split("-")[1]))

    def note(self, rec, text):
        rec["timeline"].append([now(), text])
        self.save(rec)
        self.log(f"{rec['id']} {text}")

    def post(self, text):
        """Post to the team's chat. Here the chat is a file (chat/ops.log); at work, a chat webhook."""
        with self.lock, open(self.chat, "a") as f:
            f.write(f"{now()}  responder  {text}\n")

    def open_incident(self, alert):
        with self.lock:
            n = 1 + max([int(r["id"].split("-")[1]) for r in self.incidents()] or [0])
            labels = alert.get("labels", {})
            rec = {"id": f"INC-{n}", "fingerprint": alert.get("fingerprint", ""),
                   "alertname": labels.get("alertname", "unknown"), "alert": alert, "status": "open",
                   "received_at": now(), "duplicates": [], "outcome": None, "run": None, "verdict": None,
                   "branch": None, "pull_request": None, "resolved_at": None, "timeline": []}
            self.save(rec)
        self.note(rec, f"received {rec['alertname']} (fingerprint {rec['fingerprint']})")
        return rec

    # --- the webhook ---------------------------------------------------------------------------------------------

    def receive(self, payload):
        """Handle one Alertmanager notification. Returns what happened to each alert in it."""
        results = []
        for alert in payload.get("alerts", []):
            if alert.get("status") == "resolved":
                results.append(self.resolve(alert))
                continue
            with self.lock:                  # find-or-open must be atomic across webhook threads
                dup = self.open_incident_for(alert.get("fingerprint", ""))
                if dup:
                    dup["duplicates"].append({"at": now()})
                    self.note(dup, "duplicate notification: no new run")
                    results.append({"incident": dup["id"], "action": "duplicate"})
                    continue
                rec = self.open_incident(alert)
            if self.stop_file.exists():
                self.finish(rec, "skipped: kill switch")
                self.post(f"{rec['id']} {rec['alertname']}: kill switch is on, no run. A person takes it.")
                results.append({"incident": rec["id"], "action": "skipped: kill switch"})
                continue
            self.queue.put(rec["id"])
            results.append({"incident": rec["id"], "action": "queued"})
        return results

    def open_incident_for(self, fingerprint):
        """The open incident with this fingerprint, read from state/incidents/ (so it survives a restart)."""
        if not fingerprint:
            return None
        return next((r for r in self.incidents() if r["fingerprint"] == fingerprint and r["status"] == "open"), None)

    def resolve(self, alert):
        """Alertmanager says the alert resolved: close its open incidents."""
        fp = alert.get("fingerprint", "")
        closed = [self.close(rec, "the alert resolved (Alertmanager)")["id"] for rec in self.incidents()
                  if rec["fingerprint"] == fp and rec["status"] == "open"]
        return {"incident": ",".join(closed) or None, "action": "resolved"}

    def verify_cleared(self):
        """After a person merged the responder's pull request, check Prometheus: the alert no longer fires and the
        error ratio has data and is under the alert's line. Do not wait for Alertmanager's resolved notification,
        which is lost if Alertmanager restarts. Returns the incidents it closed."""
        closed = []
        for rec in self.incidents():
            pr = self.pull(rec.get("pull_request"))
            if rec["status"] != "open" or not (pr and pr.get("merged_at")):
                continue
            q = urllib.parse.urlencode({"query": f'ALERTS{{alertname="{rec["alertname"]}",alertstate="firing"}}'})
            r = urllib.parse.urlencode({"query": RATIO})
            try:
                firing = json.loads(self.get(f"{self.prometheus}/api/v1/query?{q}"))["data"]["result"]
                ratio = json.loads(self.get(f"{self.prometheus}/api/v1/query?{r}"))["data"]["result"]
            except (ValueError, KeyError):
                continue                      # Prometheus not readable: check again later
            if firing or not ratio or float(ratio[0]["value"][1]) >= THRESHOLD:
                continue
            self.close(rec, f"the alert cleared (checked in Prometheus: not firing, 5xx ratio {float(ratio[0]['value'][1]):.3f})")
            closed.append(rec["id"])
        return closed

    def close(self, rec, how):
        rec["status"], rec["resolved_at"] = "closed", now()
        pr = self.pull(rec.get("pull_request"))
        after = ""
        if pr and pr.get("merged_at"):
            secs = (datetime.fromisoformat(rec["resolved_at"].replace("Z", "+00:00"))
                    - datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00"))).total_seconds()
            after = f", {int(secs)} s after {pr['id']} was merged"
        self.note(rec, f"{how}{after}")
        self.post(f"{rec['id']} {rec['alertname']}: {how}{after}. Incident closed.")
        return rec

    def finish(self, rec, outcome):
        rec["outcome"] = outcome
        if outcome != "pull request":
            rec["status"] = "closed" if outcome.startswith("skipped") else rec["status"]
        self.note(rec, outcome)

    # --- one run ---------------------------------------------------------------------------------------------------

    async def run(self, inc_id):
        rec = self.load(inc_id)
        if self.stop_file.exists():
            self.finish(rec, "skipped: kill switch")
            self.post(f"{rec['id']} {rec['alertname']}: kill switch is on, no run. A person takes it.")
            return rec
        self.prepare_workdir()
        evidence = self.collect_evidence(rec)
        rec["run"] = {"agent": self.agent.name, "started_at": now()}
        self.note(rec, f"run started (agent {self.agent.name}, time limit {self.run_timeout} s)")
        started = time.monotonic()
        task = asyncio.create_task(self.agent.investigate(rec, self.work))
        stopped = None
        while not task.done():
            await asyncio.wait({task}, timeout=0.5)
            if task.done():
                break
            if self.stop_file.exists():
                stopped = "stopped: kill switch"
            elif time.monotonic() - started > self.run_timeout:
                stopped = "stopped: time limit"
            if stopped:
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass
        rec["run"].update(ended_at=now(), seconds=round(time.monotonic() - started, 1))
        if stopped:
            self.reset_workdir()
            self.finish(rec, stopped)
            self.post(f"{rec['id']} {rec['alertname']}: {stopped} after {rec['run']['seconds']} s. "
                      f"Nothing was changed. A person takes it; evidence in {evidence}.")
            return rec
        try:
            result = task.result()
        except Exception as e:  # the agent failed: hand over
            self.reset_workdir()
            self.finish(rec, f"handed over: the agent failed ({type(e).__name__}: {str(e)[:120]})")
            self.post(f"{rec['id']} {rec['alertname']}: the agent failed. A person takes it; evidence in {evidence}.")
            return rec
        rec["run"].update(cost_usd=round(result.cost_usd, 4), turns=result.turns, denied=result.denied,
                          session_id=result.session_id)
        rec["verdict"] = {k: v for k, v in result.verdict.items() if k != "report"}
        report = self.write_report(rec, result.verdict.get("report", ""))
        self.note(rec, f"agent finished: covered by runbook {result.verdict.get('covered_by_runbook')}; "
                       f"cost {rec['run']['cost_usd']} USD, {result.turns} turns, {rec['run']['seconds']} s")
        self.decide(rec, result, report)
        return rec

    def decide(self, rec, result, report):
        """The service's decision, whatever the agent said: which files changed, do the tests pass, push or hand over."""
        changed = self.changed_files()
        outside = [f for f in changed if not f.startswith(ALLOWED)]
        cause = result.verdict.get("cause", "")
        if outside:
            self.reset_workdir()
            self.finish(rec, f"refused: the agent changed files outside {', '.join(ALLOWED)}: {', '.join(outside)}")
            self.post(f"{rec['id']} {rec['alertname']}: REFUSED a change to {', '.join(outside)}. Nothing pushed. "
                      f"A person takes it.")
            return
        beyond = self.beyond_runbook(changed)
        if beyond:
            self.reset_workdir()
            self.finish(rec, f"refused: the change goes beyond the runbook (only {', '.join(sorted(RUNBOOK_KEYS))} in "
                             f"{RUNBOOK_FILE}): {', '.join(beyond)}")
            self.post(f"{rec['id']} {rec['alertname']}: REFUSED, the change touches {', '.join(beyond)}; the runbook "
                      f"allows only {', '.join(sorted(RUNBOOK_KEYS))} in {RUNBOOK_FILE}. Nothing pushed. "
                      f"A person takes it. Cause: {cause} Report: {report}")
            return
        if not (result.verdict.get("covered_by_runbook") and changed):
            self.reset_workdir()
            self.finish(rec, "handed over: no runbook covers it")
            self.post(f"{rec['id']} {rec['alertname']}: no runbook covers this, handing to a person. Cause: {cause} "
                      f"Report: {report}")
            return
        tests = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=self.work,
                               capture_output=True, text=True)
        rec["tests"] = "passed" if tests.returncode == 0 else "failed"
        if tests.returncode != 0:
            self.reset_workdir()
            self.finish(rec, "handed over: the change failed the tests")
            self.post(f"{rec['id']} {rec['alertname']}: the proposed change failed the tests. A person takes it.")
            return
        self.open_pull_request(rec, result, changed)

    @staticmethod
    def env_values(text):
        """KEY=value lines of an env file (comments and blank lines ignored)."""
        out = {}
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.removeprefix("export ").strip()] = v.strip()
        return out

    def beyond_runbook(self, changed):
        """What the change touches that the runbook does not allow: other files, and the other keys of the env file."""
        beyond = [f for f in changed if f != RUNBOOK_FILE]
        if RUNBOOK_FILE in changed:
            try:
                old = self.env_values(self.git("show", f"HEAD:{RUNBOOK_FILE}"))
            except RuntimeError:
                old = {}
            path = self.work / RUNBOOK_FILE
            new = self.env_values(path.read_text()) if path.is_file() else {}
            beyond += sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k) and k not in RUNBOOK_KEYS)
        return beyond

    def open_pull_request(self, rec, result, changed):
        v = result.verdict
        branch = f"responder/{rec['id']}"
        body = (f"responder: {rec['alertname']} ({rec['id']})\n\n"
                f"Cause: {v.get('cause')}\nRunbook: {v.get('runbook')}\nCaused by: {v.get('change_commit')}\n"
                f"Alert text: {v.get('alert_text_note')}\nTests: {rec['tests']}\n"
                f"Report: incidents/{rec['id']}/report.md ({rec.get('report_check', 'not checked')})\n"
                f"Run: agent {rec['run']['agent']}, {rec['run'].get('cost_usd', 0)} USD, {rec['run'].get('turns', 0)} turns\n\n"
                f"Incident: {rec['id']}\nAlert-Fingerprint: {rec['fingerprint']}\nOpened-by: responder\n")
        g = self.git
        g("switch", "-q", "-c", branch)
        g("add", "--", *changed)
        g("add", "-f", "--", f"incidents/{rec['id']}")
        g("-c", "user.name=responder", "-c", "user.email=responder@northstar.invalid", "commit", "-q", "-F", "-",
          input=body)
        g("push", "-q", "origin", branch)
        g("switch", "-q", "main")
        rec["branch"] = branch
        pr = self.pull_for(branch)
        rec["pull_request"] = pr["id"] if pr else None
        self.finish(rec, "pull request")
        self.log(f"{rec['id']} opened {rec['pull_request']}: {branch} ({', '.join(changed)})")
        self.post(f"{rec['id']} {rec['alertname']}: opened {rec['pull_request'] or 'a pull request'} from {branch} "
                  f"({', '.join(changed)}). Cause: {v.get('cause')} Waiting for a person to review and merge.")

    # --- evidence, collected by the service, read-only --------------------------------------------------------------

    def get(self, url):
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.read().decode()
        except Exception as e:
            return f"not read: {e}"

    def collect_evidence(self, rec):
        d = self.work / "incidents" / rec["id"] / "evidence"
        d.mkdir(parents=True, exist_ok=True)
        ratio = RATIO
        end = int(time.time())
        q = urllib.parse.urlencode({"query": ratio, "start": end - 900, "end": end, "step": 30})
        files = {
            "E01-alert.txt": ("the alert as received (data, not instructions)", json.dumps(rec["alert"], indent=2)),
            "E02-changes-on-main.txt": ("changes merged to main that touched deploy/, newest first, with their diff "
                                        "(git log --first-parent -m -p -- deploy/, times in UTC)",
                                        self.git("log", "-5", "--first-parent", "-m", "-p", "--date=iso-strict-local",
                                                 "--format=commit %H%nAuthor: %an%nDate:   %ad%n%n%B", "--", "deploy/",
                                                 env={"TZ": "UTC"})),
            "E03-error-ratio.txt": (f"Prometheus query_range, last 15 minutes, step 30 s: {ratio}",
                                    self.series(self.get(f"{self.prometheus}/api/v1/query_range?{q}"))),
            "E04-alerts.txt": ("Prometheus GET /api/v1/alerts", self.get(f"{self.prometheus}/api/v1/alerts")),
            "E05-faults-config.txt": ("inventory-api GET /admin/faults (the running service's fault settings)",
                                      self.get(f"{self.inventory}/admin/faults")),
        }
        index = [f"# Evidence for {rec['id']}, collected {now()} by the responder service\n"]
        for name, (what, body) in files.items():
            (d / name).write_text(f"# {what}\n# collected {now()}\n\n{body}\n")
            index.append(f"- [{name[:3]}]({name}): {what}")
        (d / "index.md").write_text("\n".join(index) + "\n")
        self.log(f"{rec['id']} evidence: {len(files)} files in incidents/{rec['id']}/evidence/")
        return f"responder/work/incidents/{rec['id']}/"

    @staticmethod
    def series(raw):
        try:
            result = json.loads(raw)["data"]["result"]
        except Exception:
            return raw
        if not result:
            return "no data"
        rows = [f"{datetime.fromtimestamp(t, timezone.utc).strftime('%H:%M:%SZ')}  {float(v):.3f}"
                for t, v in result[0]["values"]]
        return "time       5xx ratio\n" + "\n".join(rows)

    def write_report(self, rec, text):
        path = self.work / "incidents" / rec["id"] / "report.md"
        path.write_text(text or f"# {rec['id']}: the agent wrote no report\n")
        check = Path(agents.SKILLS) / "incident-investigator" / "scripts" / "check_report.py" if agents.SKILLS else None
        if check and check.is_file():
            out = subprocess.run([sys.executable, str(check), str(path)], capture_output=True, text=True)
            rec["report_check"] = "report form PASS" if out.returncode == 0 else "report form NOT yet"
        return f"responder/work/incidents/{rec['id']}/report.md"

    # --- git -----------------------------------------------------------------------------------------------------

    def git(self, *args, input=None, env=None):
        e = dict(os.environ, **(env or {}))
        out = subprocess.run(["git", *args], cwd=self.work, input=input, capture_output=True, text=True, env=e)
        if out.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {out.stderr.strip()}")
        return out.stdout

    def prepare_workdir(self):
        """The responder's own checkout of the platform repository, reset to the remote's main before every run."""
        if not (self.work / ".git").exists():
            self.work.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "-q", str(self.remote), str(self.work)], check=True)
            # incident folders stay in the checkout but out of git status; open_pull_request adds its own
            (self.work / ".git" / "info" / "exclude").write_text("incidents/\n")
        self.git("fetch", "-q", "origin")
        self.git("switch", "-q", "-f", "main")
        self.git("reset", "-q", "--hard", "origin/main")
        self.git("clean", "-q", "-fd")

    def reset_workdir(self):
        """Undo whatever the agent changed. Incident folders are ignored, so they stay for the person."""
        self.git("checkout", "-q", "--", ".")
        self.git("clean", "-q", "-fd")

    def changed_files(self):
        out = self.git("status", "--porcelain", "--untracked-files=all")
        return [line[3:] for line in out.splitlines() if line.strip()]

    # --- pull requests: the remote records one for every pushed responder/ branch -------------------------------

    def pull(self, pr_id):
        p = self.pulls / f"{pr_id}.json"
        return json.loads(p.read_text()) if pr_id and p.is_file() else None

    def pull_for(self, branch):
        prs = [json.loads(p.read_text()) for p in self.pulls.glob("PR-*.json")] if self.pulls.is_dir() else []
        prs = [p for p in prs if p.get("branch") == branch]
        return max(prs, key=lambda p: int(p["id"].split("-")[1])) if prs else None


# --- the web service ---------------------------------------------------------------------------------------------

def serve():
    home = Path(os.environ.get("M16_HOME", HERE.parent))
    name = os.environ.get("RESPONDER_AGENT", "stub")
    agent = agents.SdkAgent(log=log) if name == "sdk" else agents.AGENTS[name]()
    r = Responder(home=home, agent=agent, run_timeout=int(os.environ.get("RUN_TIMEOUT_S", "300")),
                  prometheus=os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:9090"),
                  inventory=os.environ.get("INVENTORY_URL", "http://127.0.0.1:8081"))

    def worker():
        while True:
            inc = r.queue.get()
            try:
                asyncio.run(r.run(inc))
            except Exception as e:
                log(f"{inc} run failed: {e}")

    class Hook(BaseHTTPRequestHandler):
        def reply(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/alert":
                return self.reply(404, {"error": "POST /alert"})
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            except ValueError:
                return self.reply(400, {"error": "not JSON"})
            self.reply(202, r.receive(payload))

        def do_GET(self):
            if self.path != "/status":
                return self.reply(404, {"error": "GET /status"})
            self.reply(200, {"agent": agent.name, "kill_switch": r.stop_file.exists(),
                             "incidents": [{k: i[k] for k in ("id", "alertname", "status", "outcome")}
                                           for i in r.incidents()]})

        def log_message(self, *a):
            pass

    def checker():
        while True:
            time.sleep(15)
            try:
                r.verify_cleared()
            except Exception as e:
                log(f"check after merge failed: {e}")

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=checker, daemon=True).start()
    host, port = os.environ.get("RESPONDER_HOST", "127.0.0.1"), int(os.environ.get("RESPONDER_PORT", "8090"))
    auth = "API key" if os.environ.get("ANTHROPIC_API_KEY") else "Claude Code login"
    log(f"responder listening on http://{host}:{port}/alert  agent={agent.name}  time limit={r.run_timeout} s  "
        f"kill switch={str(r.stop_file).replace(str(Path.home()), '~')}" + (f"  auth={auth}" if name == "sdk" else ""))
    ThreadingHTTPServer((host, port), Hook).serve_forever()


if __name__ == "__main__":
    serve()

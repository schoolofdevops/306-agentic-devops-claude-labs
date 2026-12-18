#!/usr/bin/env python3
"""collect.py - gather an incident's evidence into numbered files, so every claim in a report can link to one.

  collect.py collect --out DIR [--since 30m | --from ISO [--to ISO]] [--repo PATH] [--prometheus URL]
        Run every standard check once and write DIR/evidence/E01-<name>.txt, E02-..., plus DIR/evidence/index.md.
        Run it again later (for example after a fix) and the numbers continue: nothing is overwritten.
  collect.py query --out DIR --name NAME --promql EXPR [--since 30m | --from ISO [--to ISO]] [--question TEXT]
        One more Prometheus range query, saved as the next evidence file.
  collect.py run --out DIR --name NAME -- COMMAND ...
        One more read-only command (kubectl get/describe/logs/events/top, git log/show), saved as the next file.

Reads: the cluster through KUBECONFIG (the read-only identity), Prometheus at --prometheus or $PROMETHEUS_URL
(default http://127.0.0.1:30090), and Git history from --repo (default .), after `git fetch` of its remote gitops.
Changes nothing anywhere: it only runs get, list, logs and query calls. Standard library only.

Every file starts with the evidence ID, the question it answers, the exact command or query, and the time it was
collected (UTC), so a person can run it again. Metric files list each series with its values over time.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUERIES = HERE.parent / "queries.toml"
NS = "northstar"
READ_ONLY = {
    "kubectl": {"get", "describe", "logs", "events", "top", "explain", "api-resources", "version"},
    "git": {"log", "show", "diff", "rev-parse", "branch"},
}


def utcnow():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_since(s):
    m = re.fullmatch(r"(\d+)([smh])", s.strip())
    if not m:
        raise SystemExit(f"--since takes a number and s, m or h, like 30m (got {s!r})")
    n, unit = int(m.group(1)), m.group(2)
    return timedelta(seconds=n * {"s": 1, "m": 60, "h": 3600}[unit])


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def window(args):
    end = parse_iso(args.to) if getattr(args, "to", None) else utcnow()
    if getattr(args, "from_", None):
        return parse_iso(args.from_), end
    return end - parse_since(args.since), end


def is_read_only(cmd):
    """True when cmd is a command the investigator may run: kubectl or git with a read verb, nothing chained."""
    if not cmd or cmd[0] not in READ_ONLY:
        return False
    if any(t in {";", "&&", "||", "|", ">", ">>", "<"} for t in cmd):
        return False
    verbs = [t for t in cmd[1:] if not t.startswith("-")]
    # skip option values like "-n northstar" or "-C repo": the verb is the first word in the allowed set
    for t in verbs:
        if t in READ_ONLY[cmd[0]]:
            return True
        if cmd[0] == "kubectl" and t in {"apply", "create", "delete", "edit", "patch", "scale", "annotate", "label",
                                         "exec", "rollout", "cp", "port-forward", "replace", "set", "drain",
                                         "cordon", "uncordon", "taint", "debug", "attach", "run", "expose"}:
            return False
        if cmd[0] == "git" and t in {"push", "merge", "revert", "reset", "commit", "checkout", "switch", "rebase",
                                     "cherry-pick", "tag", "am", "apply", "rm", "mv", "add"}:
            return False
    return False


def run(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "TZ": "UTC"})
    except FileNotFoundError:
        return 127, f"(not run: {cmd[0]} is not installed)"
    except subprocess.TimeoutExpired:
        return 124, f"(timed out after {timeout} s)"
    out = p.stdout
    if p.returncode != 0:
        out += ("\n" if out else "") + f"(exit {p.returncode}) {p.stderr.strip()}"
    return p.returncode, out.rstrip() or "(no output)"


class Evidence:
    def __init__(self, out_dir):
        self.dir = Path(out_dir) / "evidence"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index = self.dir / "index.md"

    def next_id(self):
        nums = [int(m.group(1)) for p in self.dir.glob("E*-*.txt") if (m := re.match(r"E(\d+)-", p.name))]
        return max(nums, default=0) + 1

    def save(self, name, question, command, body):
        n = self.next_id()
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "evidence"
        eid = f"E{n:02d}"
        path = self.dir / f"{eid}-{slug}.txt"
        collected = iso(utcnow())
        path.write_text(
            f"# {eid} {name}\n# question: {question}\n# command: {command}\n# collected: {collected}\n\n{body}\n")
        if not self.index.exists():
            self.index.write_text("# Evidence\n\n| ID | File | Question | Collected (UTC) |\n|---|---|---|---|\n")
        with self.index.open("a") as f:
            f.write(f"| {eid} | [{path.name}]({path.name}) | {question} | {collected} |\n")
        print(f"{eid}  {os.path.relpath(path)}  {question}")
        return eid


def prom_range(url, promql, start, end):
    span = max((end - start).total_seconds(), 60)
    step = max(15, int(span / 40) // 15 * 15)
    q = urllib.parse.urlencode({"query": promql, "start": start.timestamp(), "end": end.timestamp(), "step": step})
    with urllib.request.urlopen(f"{url}/api/v1/query_range?{q}", timeout=30) as r:
        data = json.load(r)
    return step, data["data"]["result"]


def fmt_value(v, as_bytes=False):
    try:
        f = float(v)
    except ValueError:
        return v
    if f != f:
        return "NaN"
    if as_bytes:
        return f"{f / 1048576:.1f}Mi"
    if abs(f) >= 1e9:  # a Unix time, such as process_start_time_seconds
        return datetime.fromtimestamp(f, timezone.utc).strftime("%H:%M:%SZ")
    return f"{f:.4g}"


def format_series(result, step, as_bytes=False):
    """One block per series: its labels, then time=value, with runs of the same value collapsed."""
    if not result:
        return "(no data: no series matched in this window)"
    lines = [f"step {step} s; a run of equal values is shown once, with the time it started and ended"]
    for s in sorted(result, key=lambda r: json.dumps(r["metric"], sort_keys=True)):
        labels = {k: v for k, v in s["metric"].items() if k not in {"__name__", "instance"}}
        lines.append("")
        lines.append("{" + ", ".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}")
        runs = []
        for ts, v in s["values"]:
            val = fmt_value(v, as_bytes)
            t = datetime.fromtimestamp(float(ts), timezone.utc).strftime("%H:%M:%SZ")
            if runs and runs[-1][2] == val:
                runs[-1][1] = t
            else:
                runs.append([t, t, val])
        lines.append("  " + "  ".join(f"{a}={v}" if a == b else f"{a}..{b}={v}" for a, b, v in runs))
    return "\n".join(lines)


def load_queries(path=QUERIES):
    with open(path, "rb") as f:
        data = tomllib.load(f)
    qs = data.get("query", [])
    for q in qs:
        for key in ("name", "question", "promql"):
            if not q.get(key):
                raise SystemExit(f"{path}: every [[query]] needs name, question and promql (missing {key})")
    return qs


def save_query(ev, url, name, question, promql, start, end):
    command = f"PromQL over {iso(start)} to {iso(end)}: {promql}"
    try:
        step, result = prom_range(url, promql, start, end)
        body = format_series(result, step, "bytes" in promql)
    except Exception as e:  # report the failure as evidence of what could not be read
        body = f"(not read: {e})"
    return ev.save(name, question, command, body)


def save_cmd(ev, name, question, cmd, shown=None):
    _, out = run(cmd)
    return ev.save(name, question, shown or " ".join(cmd), out)


def logs_cmd(pod, restarted):
    """The last lines a pod logged; for a pod that restarted, those of the container that ended (--previous)."""
    return ["kubectl", "logs", pod, "-n", NS, "--timestamps", "--tail=12"] + (["--previous"] if restarted else [])


def events_in_window(table, start):
    """Keep the header and the rows whose LAST time is in the window (rows without a time are kept)."""
    lines = table.splitlines()
    if not lines or not lines[0].startswith("LAST"):
        return table
    keep = [lines[0]]
    for row in lines[1:]:
        t = row.split()[0] if row.split() else ""
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", t) or parse_iso(t) >= start:
            keep.append(row)
    return "\n".join(keep) if len(keep) > 1 else lines[0] + "\n(no events in the window)"


def argocd_summary():
    code, out = run(["kubectl", "get", "application", "northstar", "-n", "argocd", "-o", "json"])
    if code != 0:
        return out
    app = json.loads(out)
    st = app.get("status", {})
    revs = st.get("sync", {}).get("revisions") or [st.get("sync", {}).get("revision") or "?"]
    lines = [f"sync: {st.get('sync', {}).get('status')} at {', '.join(sorted(set(r[:7] for r in revs)))}",
             f"health: {st.get('health', {}).get('status')}", "", "history (each sync Argo CD finished):"]
    for h in st.get("history", [])[-8:]:
        revs = h.get("revisions") or [h.get("revision")]
        lines.append(f"  {h.get('deployedAt')}  id {h.get('id')}  revision {revs[0][:7] if revs and revs[0] else '?'}")
    op = st.get("operationState", {})
    if op:
        lines += ["", f"last operation: {op.get('phase')}, started {op.get('startedAt')}, finished {op.get('finishedAt')}",
                  f"  message: {op.get('message')}"]
        for r in op.get("syncResult", {}).get("resources", []):
            if r.get("status") != "Synced" or r.get("message", "").startswith(("pruned", "deleted")):
                lines.append(f"  {r.get('kind')}/{r.get('name')}: {r.get('status')} {r.get('message', '')}")
    return "\n".join(lines)


def collect(args):
    ev = Evidence(args.out)
    start, end = window(args)
    url = args.prometheus
    repo = args.repo
    print(f"window {iso(start)} to {iso(end)}; evidence in {ev.dir}")

    # Alerts first: they are where the timeline starts.
    save_query(ev, url, "alerts", "Which alerts fired, and from when to when?",
               'ALERTS{alertstate="firing"}', start, end)
    # Changes: what reached main (Argo CD applies main) and what Argo CD did with it.
    run(["git", "-C", repo, "fetch", "-q", "gitops"])
    save_cmd(ev, "changes-on-main", "What changed on main in the window, and what did each change say about itself?",
             ["git", "-C", repo, "log", "gitops/main", f"--since={iso(start)}", "--date=format-local:%Y-%m-%dT%H:%M:%SZ",
              "--format=commit %h (full %H)  parents %p%nauthor %an  committed %cd%n%n%B", "--stat=100",
              "--stat-count=12"])
    ev.save("argocd-syncs", "When did Argo CD apply which revision, and what did the last sync change?",
            "kubectl get application northstar -n argocd -o json (summarised: history, last operation)",
            argocd_summary())
    # The cluster now.
    save_cmd(ev, "replicasets", "Which versions were rolled out, and when?",
             ["kubectl", "get", "replicasets", "-n", NS, "-o",
              "custom-columns=NAME:.metadata.name,CREATED:.metadata.creationTimestamp,DESIRED:.spec.replicas,"
              "READY:.status.readyReplicas,IMAGE:.spec.template.spec.containers[0].image"])
    save_cmd(ev, "pods", "Which pods run, since when, how often restarted, and why did the last container end?",
             ["kubectl", "get", "pods", "-n", NS, "-o",
              "custom-columns=POD:.metadata.name,CREATED:.metadata.creationTimestamp,READY:.status.containerStatuses[0].ready,"
              "RESTARTS:.status.containerStatuses[0].restartCount,LAST-END-REASON:.status.containerStatuses[0].lastState.terminated.reason,"
              "EXIT:.status.containerStatuses[0].lastState.terminated.exitCode,ENDED:.status.containerStatuses[0].lastState.terminated.finishedAt,"
              "IMAGE:.spec.containers[0].image"])
    save_cmd(ev, "services", "Which Services and endpoints exist?",
             ["kubectl", "get", "services,endpointslices", "-n", NS])
    cmd = ["kubectl", "get", "events", "-n", NS, "--sort-by=.lastTimestamp", "-o",
           "custom-columns=LAST:.lastTimestamp,FIRST:.firstTimestamp,COUNT:.count,TYPE:.type,REASON:.reason,"
           "OBJECT:.involvedObject.name,MESSAGE:.message"]
    _, out = run(cmd)
    ev.save("events", "What did Kubernetes record in the window (it keeps events for an hour)?",
            " ".join(cmd) + f"  (rows last seen before {iso(start)} left out)", events_in_window(out, start))
    save_cmd(ev, "rollout", "What did Argo Rollouts decide for inventory-api?",
             ["kubectl", "get", "rollout,analysisrun", "-n", NS])
    # Logs, in one file: the container that ended (--previous) for every pod that restarted, the current one for
    # the rest (the last lines of each).
    code, out = run(["kubectl", "get", "pods", "-n", NS, "-o", "json"])
    if code == 0:
        parts, cmds = [], []
        for p in json.loads(out)["items"]:
            name = p["metadata"]["name"]
            cs = (p.get("status", {}).get("containerStatuses") or [{}])[0]
            if name.startswith("postgres") or p.get("status", {}).get("phase") == "Succeeded":
                continue
            cmd = logs_cmd(name, cs.get("restartCount", 0) > 0)
            _, log = run(cmd)
            cmds.append(" ".join(cmd))
            parts.append(f"== {' '.join(cmd)}\n{log}")
        ev.save("logs", "What did each pod log last (the ended container, for a pod that restarted)?",
                "; ".join(cmds) or "(no pods)", "\n\n".join(parts) or "(no pods)")
    # Metrics, from queries.toml (add your own checks there).
    for q in load_queries(args.queries):
        save_query(ev, url, q["name"], q["question"], q["promql"], start, end)
    print(f"done: read {ev.index}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)

    def common(p, timed=True):
        p.add_argument("--out", required=True, help="the incident folder, for example incidents/INC-1")
        if timed:
            p.add_argument("--since", default="30m")
            p.add_argument("--from", dest="from_")
            p.add_argument("--to")
        p.add_argument("--prometheus", default=os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:30090"))

    c = sub.add_parser("collect")
    common(c)
    c.add_argument("--repo", default=".")
    c.add_argument("--queries", default=str(QUERIES))
    q = sub.add_parser("query")
    common(q)
    q.add_argument("--name", required=True)
    q.add_argument("--promql", required=True)
    q.add_argument("--question", default="")
    r = sub.add_parser("run")
    common(r, timed=False)
    r.add_argument("--name", required=True)
    r.add_argument("--question", default="")
    r.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)

    if args.mode == "collect":
        collect(args)
    elif args.mode == "query":
        start, end = window(args)
        save_query(Evidence(args.out), args.prometheus, args.name, args.question or args.name, args.promql, start, end)
    else:
        cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
        if not is_read_only(cmd):
            print(f"refused: {' '.join(cmd) or '(nothing)'} is not a read-only kubectl or git command", file=sys.stderr)
            return 2
        save_cmd(Evidence(args.out), args.name, args.question or args.name, cmd)
    return 0


if __name__ == "__main__":
    sys.exit(main())

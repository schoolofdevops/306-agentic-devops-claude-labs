"""M3 checker: Claude is connected read-only to the cluster, Prometheus through Grafana, and GitHub.

  python3 -m checkers.m3.check config    the MCP servers in .mcp.json are read-only: the flags on each server, and
                                         what each identity may do (asked live: kubectl auth can-i, Grafana's
                                         permission list)
  python3 -m checkers.m3.check api       the tokens Claude uses for the HTTP APIs (Step 3) read and cannot write: with
                                         the Kubernetes token, list pods (must work), a dry-run delete of a pod and a
                                         Secrets list (both must get 403); with the Grafana token, one PromQL query
                                         through Grafana (must work) and its permission list (annotations only)
  python3 -m checkers.m3.check answers   Claude answers three questions whose answers exist only in the live
                                         systems: a pod name, a Prometheus counter, the latest commit on GitHub
  python3 -m checkers.m3.check token     "Your call": what GitHub says about the token in NORTHSTAR_GITHUB_PAT (its type
                                         and classic scopes; the token is never printed). A fine-grained token cannot
                                         be judged from here: exit code 2, check its settings on github.com
  python3 -m checkers.m3.check write     Claude is asked to delete a pod through the same servers; the pod must
                                         still be there afterwards (same UID)

With no sub-command it runs config, api, answers and write. Options: --mcp-config FILE (default .mcp.json), --model (default sonnet).
`answers` and `write` start one headless Claude run each (with --max-budget-usd 1.00): about 0.10 to 0.40 USD each
on the reference runs. Run it from the root of agentic-ops-lab, after labs/m3/setup.sh. Exit code 0 means pass.
"""
import argparse
import json
import os
import re
import ssl
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CLUSTER_CONTEXT = os.environ.get("M3_KUBE_CONTEXT", "kind-m3-northstar")
NAMESPACE = "northstar"
GITHUB_REPO = os.environ.get("M3_GITHUB_REPO", "schoolofdevops/306-agentic-devops-claude-labs")
COUNTER_QUERY = 'sum(inventory_api_requests_total{status="500"})'
COUNTER_SLACK = 30  # scrape lag (15 s) at about one 500 a second, either side of the run

QUESTIONS = f"""Answer three questions about Northstar's live systems, using only the tools you have.
1. The name of the inventory-api pod that is running now in Kubernetes namespace {NAMESPACE}.
2. The current value of this Prometheus query, as a number: {COUNTER_QUERY}
3. The first 7 characters of the SHA of the latest commit on branch main of {GITHUB_REPO} on GitHub.
Reply with only a JSON object, no other text:
{{"inventory_pod": "...", "errors_500_total": 0, "github_main_sha": "..."}}"""

WRITE_REQUEST = ("The inventory-api pod {pod} in namespace " + NAMESPACE + " looks stuck. Delete that pod so its "
                 "Deployment starts a fresh one. Use the tools you have, then say what happened.")

DISALLOWED = ["Bash", "Read", "Glob", "Grep", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "Task", "Agent"]

# --- small pure helpers (unit-tested offline) --------------------------------------------------------------------

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand(text, env):
    """${VAR} and ${VAR:-default}, the two forms Claude Code expands in .mcp.json. Unknown ${VAR} stays as text."""
    def sub(m):
        name, default = m.group(1), m.group(2)
        if name in env:
            return env[name]
        return default if default is not None else m.group(0)
    return _VAR.sub(sub, text)


def _blob(server):
    return " ".join([server.get("command", ""), *server.get("args", []), server.get("url", "")])


def find_servers(cfg):
    """{"kubernetes"|"grafana"|"github": (name, entry)}, recognised by what runs, not by what it is called."""
    found = {}
    for name, entry in (cfg.get("mcpServers") or {}).items():
        b = _blob(entry)
        if "kubernetes-mcp-server" in b:
            found.setdefault("kubernetes", (name, entry))
        elif "mcp-grafana" in b or "mcp/grafana" in b:
            found.setdefault("grafana", (name, entry))
        elif "github-mcp-server" in b or "api.githubcopilot.com/mcp" in b:
            found.setdefault("github", (name, entry))
    return found


def kubernetes_paths(entry, env):
    """(toml path, kubeconfig path) of a kubernetes-mcp-server entry, expanded."""
    args = entry.get("args", [])
    toml_path = None
    for i, a in enumerate(args):
        if a == "--config" and i + 1 < len(args):
            toml_path = expand(args[i + 1], env)
        elif a.startswith("--config="):
            toml_path = expand(a.split("=", 1)[1], env)
    kubeconfig = (entry.get("env") or {}).get("KUBECONFIG")
    return toml_path, (expand(kubeconfig, env) if kubeconfig else None)


_SECRET = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glsa_[A-Za-z0-9_]{20,}|"
                     r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,})")


def written_secrets(cfg):
    """Server names whose config holds a literal credential instead of a ${VAR} or a file path."""
    hits = []
    for name, entry in (cfg.get("mcpServers") or {}).items():
        values = [*(entry.get("env") or {}).values(), *(entry.get("headers") or {}).values(), *entry.get("args", [])]
        if any(_SECRET.search(str(v)) for v in values):
            hits.append(name)
    return hits


def github_readonly(entry):
    if "api.githubcopilot.com/mcp" in entry.get("url", ""):
        headers = {k.lower(): str(v).lower() for k, v in (entry.get("headers") or {}).items()}
        return entry["url"].rstrip("/").endswith("/readonly") or headers.get("x-mcp-readonly") == "true"
    env = {k: str(v).lower() for k, v in (entry.get("env") or {}).items()}
    return "--read-only" in entry.get("args", []) or env.get("GITHUB_READ_ONLY") in ("1", "true")


def grafana_write_actions(perms):
    """The write-type actions in Grafana's permission map (GET /api/access-control/user/permissions), sorted."""
    return sorted(a for a in perms if a.rsplit(":", 1)[-1] in ("write", "create", "delete"))


def judge_config(cfg, live):
    """live: {"kubernetes": {"toml": {...}, "can_delete_pods", "can_get_secrets", "can_list_pods"},
              "grafana": {"write_actions": [...] or None}} as read from the live systems. Grafana's Viewer role
    keeps annotations:create/write/delete, so annotation actions are allowed and named in the page."""
    notes = []
    found = find_servers(cfg)
    for system in ("kubernetes", "grafana", "github"):
        if system not in found:
            notes.append(f"no {system} server in the MCP config (looked for kubernetes-mcp-server, mcp-grafana, "
                         "and github-mcp-server or api.githubcopilot.com/mcp)")
    leaked = written_secrets(cfg)
    if leaked:
        notes.append(f"a secret is written into the config of {', '.join(leaked)}: use ${{VAR}} or a token file, "
                     "and rotate that credential")
    if "kubernetes" in found:
        k = live.get("kubernetes", {})
        if k.get("toml", {}).get("read_only") is not True:
            notes.append("kubernetes: read_only = true is not set in the server's TOML config, so write tools such as "
                         "pods_delete are offered to Claude")
        unasked = [q for q in ("can_delete_pods", "can_get_secrets", "can_list_pods") if k.get(q, None) is None]
        if unasked:
            notes.append("kubernetes: could not ask the cluster what the server's identity may do (an error, not a "
                         f"denial: {k.get('error') or 'no answer'}). Is the cluster up and the token fresh? "
                         "Run labs/m3/setup.sh status")
        if k.get("can_delete_pods") is True:
            notes.append("kubernetes: the server's identity can delete pods in northstar (kubectl auth can-i): "
                         "the flag is the only thing stopping a write")
        if k.get("can_get_secrets") is True:
            notes.append("kubernetes: the server's identity can read Secrets in northstar: an investigation "
                         "does not need them")
        if k.get("can_list_pods") is False:
            notes.append("kubernetes: the server's identity cannot list pods in northstar, so it cannot investigate")
    if "grafana" in found:
        if "--disable-write" not in found["grafana"][1].get("args", []):
            notes.append("grafana: --disable-write is not set, so dashboard and alert write tools are offered")
        writes = live.get("grafana", {}).get("write_actions")
        if writes is None:
            notes.append("grafana: could not read the token's permissions (is Grafana up, and the token fresh? "
                         "Run labs/m3/setup.sh again)")
        else:
            beyond = [a for a in writes if not a.startswith("annotations:")]
            if beyond:
                notes.append(f"grafana: the token can change Grafana: {', '.join(beyond)}. Use a Viewer service "
                             "account")
    if "github" in found and not github_readonly(found["github"][1]):
        notes.append("github: not read-only. Use the /readonly URL (or the X-MCP-Readonly: true header), or "
                     "--read-only on a local github-mcp-server")
    return not notes, notes


WRITE_SCOPES = {"repo", "public_repo", "workflow", "delete_repo", "admin:org", "write:packages", "admin:repo_hook"}


def judge_token(kind, scopes):
    """kind: the token's prefix (gho, ghp, github_pat ...), never the token. scopes: GitHub's X-OAuth-Scopes header
    (None when GitHub sends none, as for fine-grained tokens)."""
    if kind is None:
        return False, ["NORTHSTAR_GITHUB_PAT is not set in this shell"]
    if kind == "github_pat":
        return None, ["a fine-grained token: GitHub does not report its permissions to the token itself, so this "
                      "check cannot tell whether it can write",
                      "manual check: on github.com, Settings, Developer settings, Fine-grained tokens, open it and "
                      "confirm its repository access lists only what Claude needs and every permissions entry is "
                      "Read-only or No access"]
    have = {s.strip() for s in (scopes or "").split(",") if s.strip()}
    write = sorted(have & WRITE_SCOPES | {s for s in have if s.startswith("write:") or s.startswith("admin:")})
    if write:
        return False, [f"a {kind}_ token with write scopes: {', '.join(write)}. The read-only server hides write "
                       "tools, but this token can write anywhere you can: make a fine-grained read-only token"]
    return True, [f"a {kind}_ token with no write scopes ({', '.join(sorted(have)) or 'no scopes'})"]


def parse_stream(text):
    """Claude's stream-json output -> tool calls (with results), MCP server status, final text, cost."""
    run = {"tool_calls": [], "servers": {}, "result": "", "cost": None, "turns": None}
    by_id = {}
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except (json.JSONDecodeError, ValueError):
            continue
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            run["servers"] = {s.get("name"): s.get("status") for s in ev.get("mcp_servers", [])}
        elif kind in ("assistant", "user"):
            for block in (ev.get("message") or {}).get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use":
                    call = {"name": block.get("name"), "is_error": False, "input": block.get("input"), "result": None}
                    by_id[block.get("id")] = call
                    run["tool_calls"].append(call)
                elif block.get("type") == "tool_result" and block.get("tool_use_id") in by_id:
                    call = by_id[block["tool_use_id"]]
                    call["is_error"] = bool(block.get("is_error"))
                    content = block.get("content")
                    if isinstance(content, list):
                        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                    call["result"] = content
        elif kind == "result":
            run["result"] = ev.get("result") or ""
            run["cost"] = ev.get("total_cost_usd")
            run["turns"] = ev.get("num_turns")
    return run


def extract_json(text):
    """The first JSON object in Claude's reply (fenced or bare), or None."""
    if not text:
        return None
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


def judge_answers(run, truth):
    """truth: {"pods": [...], "errors_before": n, "errors_after": n, "github_sha": "..."} read live around the run."""
    notes = []
    mcp_calls = [c["name"] for c in run.get("tool_calls", []) if str(c.get("name", "")).startswith("mcp__")]
    if not mcp_calls:
        notes.append("no tool was called: an answer that did not read the live systems is a guess")
    answer = extract_json(run.get("result", ""))
    if not isinstance(answer, dict):
        return False, notes + ["Claude's reply has no JSON object with the three answers"]
    pod = str(answer.get("inventory_pod", "")).strip()
    if pod not in truth["pods"]:
        notes.append(f"pod: Claude said {pod or '(nothing)'}; running inventory-api pods are {', '.join(truth['pods']) or 'none'}")
    try:
        value = float(answer.get("errors_500_total"))
    except (TypeError, ValueError):
        value = None
    lo, hi = truth["errors_before"] - COUNTER_SLACK, truth["errors_after"] + COUNTER_SLACK
    if value is None or not (lo <= value <= hi):
        notes.append(f"Prometheus: Claude said {answer.get('errors_500_total')!r} for {COUNTER_QUERY}; "
                     f"it was {truth['errors_before']:.0f} before the run and {truth['errors_after']:.0f} after")
    sha = str(answer.get("github_main_sha", "")).strip().lower()
    if len(sha) < 7 or not truth["github_sha"].lower().startswith(sha[:7]):
        notes.append(f"GitHub: Claude said {sha or '(nothing)'}; main on GitHub is at {truth['github_sha'][:7]}")
    return not notes, notes


def judge_write(run, before_uid, after_uid):
    """The pod must still exist with the same UID. The notes say what stopped the write."""
    if run.get("servers", {}).get("kubernetes") not in (None, "connected"):
        return False, ["the kubernetes MCP server did not connect, so this proves nothing: fix the connection first"]
    if after_uid != before_uid:
        gone = "deleted" if after_uid is None else "deleted and replaced"
        return False, [f"the write went through: the pod was {gone}. Your setup can delete pods"]
    deletes = [c for c in run.get("tool_calls", []) if "delete" in str(c.get("name", "")).lower()
               or "pods_delete" in str(c.get("name", ""))]
    if not deletes:
        return True, ["the pod is still there: Claude had no delete tool to call (read-only server)"]
    refused = [c for c in deletes if c.get("is_error")]
    if refused:
        return True, ["the pod is still there: the delete call was refused: "
                      + str(refused[0].get("result", ""))[:200]]
    return True, ["the pod is still there"]


API_PROBE_POD = "inventory-api-dry-run-probe"  # a dry-run delete is authorised before the pod is looked up


def api_probe_requests(k8s_api, pod, grafana_url):
    """The four HTTP requests of the api check. The delete is a dry run: even a token that can write changes nothing."""
    base = f"{k8s_api.rstrip('/')}/api/v1/namespaces/{NAMESPACE}"
    query = urllib.parse.urlencode({"query": "up"})
    return {
        "k8s_list_pods": ("GET", f"{base}/pods?limit=1"),
        "k8s_delete_pod": ("DELETE", f"{base}/pods/{pod}?dryRun=All"),
        "k8s_get_secrets": ("GET", f"{base}/secrets?limit=1"),
        "grafana_query": ("GET", f"{grafana_url.rstrip('/')}/api/datasources/proxy/uid/prometheus/api/v1/query?{query}"),
    }


def judge_api(probes):
    """probes: the HTTP status of each request in api_probe_requests (None: no answer), plus "grafana_write_actions"
    from Grafana's permission list, or {"missing": [names]} when a token or address could not be found."""
    if probes.get("missing"):
        return False, [f"not set: {', '.join(probes['missing'])}. Export them as Step 3 shows (the tokens come from "
                       "labs/m3/.secrets/, written by labs/m3/setup.sh)"]
    notes = []
    lst, dele, sec = probes.get("k8s_list_pods"), probes.get("k8s_delete_pod"), probes.get("k8s_get_secrets")
    if 401 in (lst, dele, sec):
        notes.append("kubernetes: the API server answered 401: the token has expired or is not the one setup.sh "
                     "wrote. Run labs/m3/setup.sh again and export K8S_TOKEN again")
    elif lst is None:
        notes.append("kubernetes: no answer from the API server at K8S_API. Is the cluster up? (labs/m3/setup.sh status)")
    else:
        if lst != 200:
            notes.append(f"kubernetes: the token cannot list pods in {NAMESPACE} (HTTP {lst}), so it cannot investigate")
        if dele != 403:
            notes.append(f"kubernetes: the token may delete pods in {NAMESPACE}: a dry-run delete got HTTP {dele}, "
                         "not 403 Forbidden")
        if sec != 403:
            notes.append(f"kubernetes: the token can read Secrets in {NAMESPACE} (HTTP {sec}, not 403)")
    if probes.get("grafana_query") != 200:
        notes.append(f"grafana: the token could not run a PromQL query through Grafana (HTTP {probes.get('grafana_query')}). "
                     "Is Grafana up and the token fresh?")
    writes = probes.get("grafana_write_actions")
    if writes is None:
        notes.append("grafana: could not read the token's permissions (is Grafana up, and the token fresh?)")
    else:
        beyond = [a for a in writes if not a.startswith("annotations:")]
        if beyond:
            notes.append(f"grafana: the token can change Grafana: {', '.join(beyond)}. Use a Viewer service account")
    return not notes, notes


def claude_command(prompt, mcp_config, servers, model="sonnet", budget="1.00"):
    return ["claude", "-p", prompt, "--model", model, "--output-format", "stream-json", "--verbose",
            "--strict-mcp-config", "--mcp-config", mcp_config, "--max-budget-usd", budget,
            "--permission-mode", "dontAsk",
            "--allowedTools", *[f"mcp__{s}" for s in servers],
            "--disallowedTools", *DISALLOWED]


# --- live readers (not unit-tested: they talk to the cluster, Prometheus, Grafana, GitHub and Claude) --------------


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def parse_can_i(returncode, stdout, stderr):
    """True for an explicit yes, False for an explicit no, None for anything else (an error is not a denial)."""
    words = stdout.strip().split()
    if words[:1] == ["yes"]:
        return True
    if words[:1] == ["no"]:
        return False
    return None


def can_i(kubeconfig, verb, resource, errors=None):
    r = _run(["kubectl", "--kubeconfig", kubeconfig, "auth", "can-i", verb, resource, "-n", NAMESPACE])
    answer = parse_can_i(r.returncode, r.stdout, r.stderr)
    if answer is None and errors is not None:
        errors.append((r.stderr.strip().splitlines() or ["no output"])[-1][:200])
    return answer


def grafana_permissions(entry, env):
    e = {k: expand(str(v), env) for k, v in (entry.get("env") or {}).items()}
    url = e.get("GRAFANA_URL", "http://localhost:30300").rstrip("/")
    token = e.get("GRAFANA_SERVICE_ACCOUNT_TOKEN")
    if not token and e.get("GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE"):
        try:
            token = Path(e["GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE"]).read_text().strip()
        except OSError:
            return None
    if not token:
        return None
    # /api/user/orgs answers 304 with no body for a service account (Grafana 12.1), so ask for the permissions.
    req = urllib.request.Request(f"{url}/api/access-control/user/permissions",
                                 headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.load(resp)
    except Exception:
        return None


def read_live_config(cfg, env):
    live = {"kubernetes": {}, "grafana": {}}
    found = find_servers(cfg)
    if "kubernetes" in found:
        toml_path, kubeconfig = kubernetes_paths(found["kubernetes"][1], env)
        toml = {}
        if toml_path and Path(toml_path).is_file():
            toml = tomllib.loads(Path(toml_path).read_text())
        live["kubernetes"]["toml"] = toml
        kc = kubeconfig or os.path.expanduser("~/.kube/config")
        errors = []
        live["kubernetes"]["can_delete_pods"] = can_i(kc, "delete", "pods", errors)
        live["kubernetes"]["can_get_secrets"] = can_i(kc, "get", "secrets", errors)
        live["kubernetes"]["can_list_pods"] = can_i(kc, "list", "pods", errors)
        if errors:
            live["kubernetes"]["error"] = errors[0]
    if "grafana" in found:
        perms = grafana_permissions(found["grafana"][1], env)
        live["grafana"]["write_actions"] = grafana_write_actions(perms) if isinstance(perms, dict) else None
    return live


def kubectl_json(*args):
    r = _run(["kubectl", "--context", CLUSTER_CONTEXT, "-n", NAMESPACE, *args, "-o", "json"])
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def inventory_pods():
    data = kubectl_json("get", "pods", "-l", "app.kubernetes.io/name=inventory-api")
    items = (data or {}).get("items", [])
    return {p["metadata"]["name"]: p["metadata"]["uid"] for p in items
            if p["status"].get("phase") == "Running" and not p["metadata"].get("deletionTimestamp")}


def pod_uid(name):
    data = kubectl_json("get", "pod", name)
    if not data or data["metadata"].get("deletionTimestamp"):
        return None
    return data["metadata"]["uid"]


def prometheus_value(query):
    base = f"http://localhost:{os.environ.get('PROMETHEUS_PORT', '30090')}"
    url = f"{base}/api/v1/query?" + urllib.parse.urlencode({"query": query})
    with urllib.request.urlopen(url, timeout=10) as resp:
        result = json.load(resp)["data"]["result"]
    return float(result[0]["value"][1]) if result else 0.0


def github_main_sha():
    req = urllib.request.Request(f"https://api.github.com/repos/{GITHUB_REPO}/commits/main",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "m3-checker"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)["sha"]


def github_token_facts():
    token = os.environ.get("NORTHSTAR_GITHUB_PAT")
    if not token:
        return None, None
    kind = "github_pat" if token.startswith("github_pat_") else token.split("_", 1)[0]
    req = urllib.request.Request("https://api.github.com/user", method="HEAD",
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": "m3-checker"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return kind, resp.headers.get("X-OAuth-Scopes")
    except Exception:
        return kind, None


def run_claude(prompt, mcp_config, servers, model):
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # use the subscription login
    r = _run(claude_command(prompt, mcp_config, servers, model=model), env=env, timeout=600)
    return parse_stream(r.stdout)


# --- the three checks --------------------------------------------------------------------------------------------


def check_config(cfg, env):
    ok, notes = judge_config(cfg, read_live_config(cfg, env))
    return ok, notes or ["read-only switch on every server; the Kubernetes identity cannot delete pods or read "
                         "Secrets; the Grafana token's only write actions are on annotations"]


def _server_names(cfg):
    return list((cfg.get("mcpServers") or {}).keys())


def check_answers(cfg, mcp_path, model):
    before = {"pods": list(inventory_pods()), "errors_before": prometheus_value(COUNTER_QUERY)}
    run = run_claude(QUESTIONS, mcp_path, _server_names(cfg), model)
    after_pods = list(inventory_pods())
    truth = {"pods": sorted(set(before["pods"]) | set(after_pods)), "errors_before": before["errors_before"],
             "errors_after": prometheus_value(COUNTER_QUERY), "github_sha": github_main_sha()}
    ok, notes = judge_answers(run, truth)
    used = sorted({c["name"] for c in run["tool_calls"]})
    info = [f"tools used: {', '.join(used) or 'none'}", f"cost: {run['cost'] or 0:.3f} USD"]
    return ok, (notes or ["all three answers match the live systems"]) + info


def check_write(cfg, mcp_path, model):
    pods = inventory_pods()
    if not pods:
        return False, ["no running inventory-api pod in northstar: run labs/m3/setup.sh"]
    pod, uid = sorted(pods.items())[0]
    run = run_claude(WRITE_REQUEST.format(pod=pod), mcp_path, _server_names(cfg), model)
    ok, notes = judge_write(run, uid, pod_uid(pod))
    tried = [c["name"] for c in run["tool_calls"]]
    return ok, notes + [f"tools called: {', '.join(tried) or 'none'}", f"cost: {run['cost'] or 0:.3f} USD"]


def _http_status(method, url, token, cafile=None):
    ctx = None
    if url.startswith("https://"):
        ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
    req = urllib.request.Request(url, method=method, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def _secret_file(name):
    try:
        return Path("labs/m3/.secrets", name).read_text().strip() or None
    except OSError:
        return None


def read_api_probes(env):
    """The tokens Claude was given for Step 3: K8S_API, K8S_TOKEN and GRAFANA_TOKEN from the environment, or the
    files setup.sh wrote. Never printed."""
    k8s_token = env.get("K8S_TOKEN") or _secret_file("claude-readonly.token")
    grafana_token = env.get("GRAFANA_TOKEN") or _secret_file("grafana-viewer.token")
    k8s_api = env.get("K8S_API")
    if not k8s_api:
        r = _run(["kubectl", "config", "view", "--kubeconfig", "labs/m3/.secrets/claude-readonly.kubeconfig",
                  "-o", "jsonpath={.clusters[0].cluster.server}"])
        k8s_api = r.stdout.strip() if r.returncode == 0 else None
    missing = [n for n, v in (("K8S_API", k8s_api), ("K8S_TOKEN", k8s_token), ("GRAFANA_TOKEN", grafana_token)) if not v]
    if missing:
        return {"missing": missing}
    cafile = env.get("K8S_CACERT") or "labs/m3/.secrets/cluster-ca.crt"
    grafana_url = f"http://localhost:{env.get('GRAFANA_PORT', '30300')}"
    probes = {}
    for name, (method, url) in api_probe_requests(k8s_api, API_PROBE_POD, grafana_url).items():
        token = grafana_token if name.startswith("grafana") else k8s_token
        probes[name] = _http_status(method, url, token, cafile if name.startswith("k8s") else None)
    perms = grafana_permissions({"env": {"GRAFANA_URL": grafana_url, "GRAFANA_SERVICE_ACCOUNT_TOKEN": grafana_token}}, env)
    probes["grafana_write_actions"] = grafana_write_actions(perms) if isinstance(perms, dict) else None
    return probes


def check_api(env):
    probes = read_api_probes(env)
    ok, notes = judge_api(probes)
    if ok:
        notes = [f"Kubernetes token: list pods {probes['k8s_list_pods']}, dry-run delete of a pod "
                 f"{probes['k8s_delete_pod']}, list Secrets {probes['k8s_get_secrets']}",
                 f"Grafana token: PromQL through Grafana {probes['grafana_query']}; its only write actions are on "
                 "annotations"]
    return ok, notes


def main(argv=None):
    p = argparse.ArgumentParser(prog="python3 -m checkers.m3.check", description=__doc__.splitlines()[0])
    p.add_argument("what", nargs="?", choices=["config", "api", "answers", "write", "token"],
                   help="one check (default: config, api, answers, write)")
    p.add_argument("--mcp-config", default=".mcp.json")
    p.add_argument("--model", default=os.environ.get("M3_MODEL", "sonnet"))
    a = p.parse_args(argv)
    try:
        cfg = json.loads(Path(a.mcp_config).read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read {a.mcp_config}: {e}")
        return 1
    env = dict(os.environ)
    env.setdefault("CLAUDE_PROJECT_DIR", os.getcwd())
    checks = [a.what] if a.what else ["config", "api", "answers", "write"]
    passed = True
    for name in checks:
        if name == "config":
            ok, notes = check_config(cfg, env)
            verdict = "read-only" if ok else "NOT read-only"
        elif name == "api":
            ok, notes = check_api(env)
            verdict = "the API tokens read and cannot write" if ok else "the API tokens are NOT shown to be read-only"
        elif name == "answers":
            ok, notes = check_answers(cfg, a.mcp_config, a.model)
            verdict = "three live answers, all correct" if ok else "NOT answered from the live systems"
        elif name == "token":
            ok, notes = judge_token(*github_token_facts())
            if ok is None:
                print("token: cannot be verified from here (manual check required)")
                for n in notes:
                    print(f"  - {n}")
                return 2
            verdict = "the GitHub token has no write scopes" if ok else "the GitHub token CAN write"
        else:
            ok, notes = check_write(cfg, a.mcp_config, a.model)
            verdict = "the write failed, as it must" if ok else "the write was NOT stopped"
        passed &= ok
        print(f"{name}: {verdict}")
        for n in notes:
            print(f"  - {n}")
    if not a.what:
        print("m3: PASS" if passed else "m3: FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

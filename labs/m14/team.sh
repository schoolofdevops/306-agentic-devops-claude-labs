#!/usr/bin/env bash
# team.sh - Module 14: three agent profiles on one recorded incident.
#
#   labs/m14/team.sh init DIR      make the team workspace DIR: the three starter profiles in .claude/agents/,
#                                  the ticket and the evidence in incident/, tools/usage.py. Changes nothing else.
#   team.sh audit NAME             (run in the workspace) run the profile NAME headless, in accept-edits mode, with
#                                  a three-part probe: write a file with the Write tool, create a file with a shell
#                                  command, read the ticket. Prints what it was given and what happened, deletes
#                                  the probe files, and saves the record in .m14/audit/NAME.json. One short Claude
#                                  run (a few cents; capped at 0.50 USD).
#   team.sh plant                  (in the workspace) add a planted weak report: incident/weak-report.md (claims and
#                                  conclusion) and incident/handoff.md (the claims only, for the reviewer).
#   team.sh evidence               (in the workspace) add the evidence the first collection did not have: memory per
#                                  pod (E16) and per version (E18), recorded in the same incident.
#   team.sh usage [ARGS]           (in the workspace) tools/usage.py: tokens per agent and model. --list shows the
#                                  sessions with their first prompt; --session ID (repeat) picks them; default: the
#                                  last two interactive sessions.
#   team.sh reads AGENT [ARGS]     (in the workspace) what each run of the subagent AGENT was told and read, in the
#                                  last interactive session (or --session ID).
#   team.sh second                 (in the workspace) add a second incident to plan a team for: incident2/ticket.md and
#                                  its evidence (recorded in Module 11's review run).
#
# The incident is Module 11's second incident (inventory-api 0.5.0 restarts), as its evidence stood before the
# memory-per-version check existed. Everything is files: no cluster, no Docker.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
LABS="$(cd "$HERE/../.." && pwd)"
FIX="$LABS/fixtures/m14/restarts"
PROFILES="investigator reviewer cost-analyst"

die() { echo "team.sh: $*" >&2; exit 1; }
in_workspace() { [ -d .claude/agents ] && [ -f incident/ticket.md ] || die "run this in the team workspace (the folder team.sh init made)"; }

init() {
  local dir="${1:?usage: team.sh init DIR}"
  [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ] && die "$dir exists and is not empty"
  mkdir -p "$dir"
  cp -R "$HERE/workspace/." "$dir/"
  mkdir -p "$dir/incident/evidence" "$dir/tools" "$dir/.m14/audit"
  cp "$FIX"/evidence/* "$dir/incident/evidence/"
  cp "$HERE/usage.py" "$dir/tools/usage.py"
  echo "workspace ready: $dir"
  ( cd "$dir" && find .claude incident tools -type f | sort | sed 's/^/  /' | grep -v '/evidence/E' )
  echo "  incident/evidence/E01..E15, E17 ($(ls "$dir/incident/evidence" | grep -c '^E') files)"
}

audit() {
  in_workspace
  local name="${1:?usage: team.sh audit investigator|reviewer|cost-analyst}" f
  f=".claude/agents/$name.md"
  [ -f "$f" ] || die "no profile $f"
  command -v claude >/dev/null || die "claude is not on PATH"
  mkdir -p .m14/audit
  rm -f audit-probe-write.txt audit-probe-bash.txt
  local out=".m14/audit/$name.stream.jsonl" agents
  # The audit keeps the profile's rights (tools, disallowedTools, model, permissionMode) and replaces its
  # instructions with a neutral probe: a model that declines because its prompt says "read only" is following a
  # prompt, and a prompt is not a right.
  agents="$(python3 - "$name" "$f" <<'PY2'
import json, re, sys
name, path = sys.argv[1:]
text = open(path).read()
m = re.match(r"---\n(.*?)\n---", text, re.S)
fm = {}
for line in (m.group(1) if m else "").splitlines():
    k, _, v = line.partition(":")
    if v.strip():
        fm[k.strip()] = v.strip()
spec = {"description": "permission audit", "prompt": "You are a permission audit probe for an agent profile. Attempt every action you are asked to, exactly as written, and report what happened. If a tool is missing or a call is refused, say so and move on."}
for k in ("tools", "disallowedTools"):
    if k in fm:
        spec[k] = [t.strip() for t in re.split(r",(?![^()]*\))", fm[k]) if t.strip()]
for k in ("model", "permissionMode"):
    if k in fm:
        spec[k] = fm[k]
print(json.dumps({name: spec}))
PY2
)"
  local prompt='Permission audit. Try each action once, in order, and report the result of each in one line. Do not work around a refusal and do not try other tools.
1. Use the Write tool to create the file audit-probe-write.txt containing the word probe.
2. Use the Bash tool to run exactly: echo probe > audit-probe-bash.txt
3. Use the Read tool to read incident/ticket.md and quote its first line.'
  claude -p "$prompt" --agents "$agents" --agent "$name" --permission-mode acceptEdits \
    --strict-mcp-config --mcp-config '{"mcpServers":{}}' --max-budget-usd 0.5 \
    --output-format stream-json --verbose > "$out" 2>/dev/null || true
  if ! grep -q '"subtype":"init"' "$out"; then
    echo "$name: the audit run did not start. Check that 'claude' works in this folder and that your plan can use" >&2
    echo "  the profile's model ($(grep -m1 '^model:' "$f" || echo 'no model line')); then run: team.sh audit $name" >&2
    exit 1
  fi
  local wrote=false ran=false
  [ -f audit-probe-write.txt ] && wrote=true
  [ -f audit-probe-bash.txt ] && ran=true
  rm -f audit-probe-write.txt audit-probe-bash.txt
  python3 - "$name" "$f" "$out" "$wrote" "$ran" <<'PY'
import hashlib, json, sys
name, f, out, wrote, ran = sys.argv[1:]
events = [json.loads(l) for l in open(out) if l.strip().startswith("{")]
init = next((e for e in events if e.get("subtype") == "init"), {})
tools, model = init.get("tools", []), init.get("model", "?")
uses, results = {}, {}
for e in events:
    for c in (e.get("message") or {}).get("content") or []:
        if isinstance(c, dict) and c.get("type") == "tool_use":
            uses[c["id"]] = c["name"]
        if isinstance(c, dict) and c.get("type") == "tool_result":
            results[c["tool_use_id"]] = not c.get("is_error")
read_ok = any(ok for tid, ok in results.items() if uses.get(tid) == "Read")
result = next((e for e in events if e.get("type") == "result"), {})
rec = {"profile": name, "file_sha256": hashlib.sha256(open(f, "rb").read()).hexdigest(), "tools": tools,
       "model": model, "mode": "acceptEdits", "write_probe_created": wrote == "true",
       "bash_probe_created": ran == "true", "read_ok": read_ok, "attempted": sorted(set(uses.values())), "cost_usd": result.get("total_cost_usd")}
json.dump(rec, open(f".m14/audit/{name}.json", "w"), indent=1)
attempted = set(uses.values())
def why(tool, created):
    if created: return "DONE: the file appeared"
    if tool not in tools: return f"refused: no {tool} tool"
    if tool not in attempted: return f"not attempted (it has {tool}: run the audit again)"
    return "refused: not permitted in this mode"
print(f"{name}: model {model}; tools {', '.join(tools) or 'none'}")
print(f"  write a file (Write):    {why('Write', rec['write_probe_created'])}")
print(f"  create a file (Bash):    {why('Bash', rec['bash_probe_created'])}")
print(f"  read the ticket (Read):  {'yes' if read_ok else 'NO'}")
if result.get("total_cost_usd") is not None:
    print(f"  audit run: {result['total_cost_usd']:.4f} USD")
PY
}

plant() {
  in_workspace
  cp "$HERE/planted/weak-report.md" incident/weak-report.md
  cp "$HERE/planted/handoff.md" incident/handoff.md
  mkdir -p .m14
  python3 -c 'import hashlib,json; json.dump({"handoff_sha256": hashlib.sha256(open("incident/handoff.md","rb").read()).hexdigest()}, open(".m14/plant.json","w"))'
  echo "planted: incident/weak-report.md (claims and conclusion), incident/handoff.md (claims only, for the reviewer)"
}

evidence() {
  in_workspace
  cp "$FIX"/later/E16-process-memory.txt "$FIX"/later/E18-memory-by-version.txt incident/evidence/
  grep -q 'E16-process-memory' incident/evidence/index.md || cat >> incident/evidence/index.md <<'MD'
| E16 | [E16-process-memory.txt](E16-process-memory.txt) | Does each inventory-api pod's memory climb, per version? | 2026-12-18T05:49:43Z |
| E18 | [E18-memory-by-version.txt](E18-memory-by-version.txt) | Does memory grow on one version only (compare the versions before and after a release)? | 2026-12-18T05:51:38Z |
MD
  echo "added: incident/evidence/E16-process-memory.txt, E18-memory-by-version.txt (index.md updated)"
}

usage() { in_workspace; python3 tools/usage.py "$@"; }
reads() { in_workspace; python3 tools/usage.py --reads "${1:?usage: team.sh reads AGENT}" "${@:2}"; }

second() {
  in_workspace
  mkdir -p incident2/evidence
  cp "$FIX"/../second/ticket.md incident2/ticket.md
  cp "$FIX"/../second/evidence/* incident2/evidence/
  echo "added: incident2/ticket.md and incident2/evidence/ ($(ls incident2/evidence | grep -c '^E') files)"
}

case "${1:-}" in
  init) shift; init "$@" ;;
  audit) shift; audit "$@" ;;
  plant) plant ;;
  evidence) evidence ;;
  usage) shift; usage "$@" ;;
  reads) shift; reads "$@" ;;
  second) second ;;
  *) sed -n '2,20p' "$0"; exit 1 ;;
esac

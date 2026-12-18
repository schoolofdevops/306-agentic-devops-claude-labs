#!/usr/bin/env bash
# The nightly security audit, unattended: one headless Claude run, read-only, with named MCP servers (none), a spend
# cap, structured output and a heartbeat line. A script decides whether the night worked, never the exit code alone.
cd "$(dirname "$0")" && source ./audit.env
MODEL=haiku    # named once, here: the model sets the cost of every night (see the project page)
BUDGET=1.00    # USD: the run stops when Claude Code's own estimate reaches it
night=$(date -u +%Y-%m-%dT%H%M%SZ); out=runs/security-$night.json; mkdir -p runs

# 0. The kill switch: while a file named STOP is here, every run stops before it starts.
[[ -f STOP ]] && { python3 tools/night.py fail security "$night" "stopped: the STOP file is there"; exit 1; }

# 1. Preflight: can the audit's identity read the account at all? Costs nothing, and no Claude run when it cannot.
if ! who=$(aws sts get-caller-identity --output json 2>&1); then
  python3 tools/night.py fail security "$night" "credentials: $(echo "$who" | tr -s '\n' ' ' | sed 's/^ *//; s/ *$//')"; exit 1
fi

# 2. The run: read-only tools only, no MCP servers, the spend cap, the answer as JSON in a fixed shape.
claude -p "$(cat prompts/security.txt)" --model "$MODEL" --max-budget-usd "$BUDGET" \
  --strict-mcp-config --mcp-config mcp/none.json \
  --output-format json --json-schema "$(cat schemas/security.json)" \
  --tools "Skill,Bash,Read" --allowedTools "${READ_ONLY_SECURITY[@]}" > "$out"

# 3. The heartbeat: every check must have read something, with no error; then each finding is filed once.
python3 tools/night.py security "$out" "$night"

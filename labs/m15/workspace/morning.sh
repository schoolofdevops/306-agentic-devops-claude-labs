#!/usr/bin/env bash
# The 7 a.m. health report: the simplest scheduled agent. One headless run on the cheapest model, no MCP servers,
# a small spend cap, a fixed answer shape, and one heartbeat line.
cd "$(dirname "$0")" && source ./audit.env
MODEL=haiku    # reading a list and writing five lines: the cheapest model is enough
BUDGET=0.25
day=$(date -u +%Y-%m-%d); out=runs/morning-$day.json; mkdir -p runs

# The kill switch: while a file named STOP is here, every run stops before it starts.
[[ -f STOP ]] && { python3 tools/night.py fail morning "$day" "stopped: the STOP file is there"; exit 1; }

if ! who=$(aws sts get-caller-identity --output json 2>&1); then
  python3 tools/night.py fail morning "$day" "credentials: $(echo "$who" | tr -s '\n' ' ' | sed 's/^ *//; s/ *$//')"; exit 1
fi

claude -p "$(cat prompts/health.txt)" --model "$MODEL" --max-budget-usd "$BUDGET" \
  --strict-mcp-config --mcp-config mcp/none.json \
  --output-format json --json-schema "$(cat schemas/health.json)" \
  --tools "Bash,Read,Glob,Grep" --allowedTools "Bash(aws ec2 describe-instances*)" "Bash(tail *)" Read Glob Grep > "$out"

python3 tools/night.py health "$out" "$day"

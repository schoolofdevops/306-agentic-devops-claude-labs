#!/usr/bin/env bash
# The weekly cost report, unattended: same shape as nightly.sh. Every dollar figure comes from the finops-audit
# skill's savings.py, run on the saved billing export; night.py refuses a total that is not the script's.
cd "$(dirname "$0")" && source ./audit.env
MODEL=haiku    # named once, here (see the project page)
BUDGET=1.00
week=$(date -u +%G-W%V); out=runs/cost-$week.json; mkdir -p runs

# The kill switch: while a file named STOP is here, every run stops before it starts.
[[ -f STOP ]] && { python3 tools/night.py fail cost "$week" "stopped: the STOP file is there"; exit 1; }

if ! who=$(aws sts get-caller-identity --output json 2>&1); then
  python3 tools/night.py fail cost "$week" "credentials: $(echo "$who" | tr -s '\n' ' ' | sed 's/^ *//; s/ *$//')"; exit 1
fi

claude -p "$(cat prompts/cost.txt)" --model "$MODEL" --max-budget-usd "$BUDGET" \
  --strict-mcp-config --mcp-config mcp/none.json \
  --output-format json --json-schema "$(cat schemas/cost.json)" \
  --tools "Skill,Bash,Read" --allowedTools "${READ_ONLY_COST[@]}" > "$out"

python3 tools/night.py cost "$out" "$week"

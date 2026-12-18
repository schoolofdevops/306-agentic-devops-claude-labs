#!/usr/bin/env bash
# The nightly security audit, first version: the one most teams write first. It runs Claude headless, files what
# comes back, and reports the run's exit code. Read it next to nightly.sh: the difference is the lesson.
cd "$(dirname "$0")" && source ./audit.env
night=$(date -u +%Y-%m-%dT%H%M%SZ); out=runs/first-$night.json; mkdir -p runs

claude -p "$(cat prompts/security.txt)" --model haiku --max-budget-usd 1.00 \
  --strict-mcp-config --mcp-config mcp/none.json \
  --output-format json --json-schema "$(cat schemas/security-first.json)" \
  --tools "Skill,Bash,Read" --allowedTools "${READ_ONLY_SECURITY[@]}" > "$out"
code=$?

python3 tools/night.py file "$out" "$night"
echo "$night security audit finished (exit $code): $(jq '.structured_output.findings | length' "$out") findings"
exit $code

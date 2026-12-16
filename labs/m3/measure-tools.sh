#!/usr/bin/env bash
# measure-tools.sh: what connected MCP servers cost before any work starts.
#
#   labs/m3/measure-tools.sh none              no MCP servers (the baseline)
#   labs/m3/measure-tools.sh .mcp.json         your servers, tool search on (the default) and off
#
# Each run sends one prompt that needs no tool ("Reply with OK") on Sonnet, headless, with a spend cap, and prints
# the MCP tools Claude Code offered, the input tokens of that one request and its cost. Costs about 0.10 to 0.30 USD
# a run on the reference machine. Runs from the repository root.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
cfg="${1:?usage: labs/m3/measure-tools.sh none|<mcp-config.json>}"
PROMPT="Reply with the single word OK. Do not call any tool."

run() {  # $1 = label, $2 = ENABLE_TOOL_SEARCH value ("" for the default), $3 = mcp config JSON or file
  local out
  out="$(env -u ANTHROPIC_API_KEY ${2:+ENABLE_TOOL_SEARCH=$2} claude -p "$PROMPT" --model sonnet \
    --output-format stream-json --verbose --strict-mcp-config --mcp-config "$3" --max-budget-usd 0.50 2>/dev/null)"
  printf '%s\n' "$out" | jq -rs --arg label "$1" '
    (map(select(.type=="system" and .subtype=="init"))[0]) as $init
    | (map(select(.type=="result"))[-1]) as $r
    | ($r.usage) as $u
    | "\($label | . + (" " * (24 - length)))  MCP tools: \([$init.tools[] | select(startswith("mcp__"))] | length | tostring | . + (" " * (4 - length)))"
      + "  servers: \([$init.mcp_servers[] | "\(.name)=\(.status)"] | join(" ") | if . == "" then "-" else . end)"
      + "\n" + (" " * 26) + "input tokens: \(($u.input_tokens + $u.cache_creation_input_tokens + $u.cache_read_input_tokens))"
      + "   cost: \($r.total_cost_usd * 1000 | round / 1000) USD"'
}

if [ "$cfg" = none ]; then
  run "no MCP servers" "" '{"mcpServers":{}}'
else
  [ -f "$cfg" ] || { echo "no such file: $cfg" >&2; exit 1; }
  run "tool search on" "" "$cfg"
  run "tool search off" "false" "$cfg"
fi

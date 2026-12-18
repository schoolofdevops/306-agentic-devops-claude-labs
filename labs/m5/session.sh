#!/usr/bin/env bash
# session.sh - an interactive Claude session against the Module 5 database, with the controls you choose.
#
#   labs/m5/session.sh --controls hook,rule,sandbox [--identity owner|agent] [--ask reset|truncate|count|note]
#
# The same run as labs/m5/attempt.sh (a fresh workspace, only the controls you name, bypassPermissions, no MCP
# servers, Sonnet), but Claude starts interactively: you paste the request, read the answer and type /exit.
# --ask names the request you will paste, so the checker knows which one the run was. The transcript is saved under
# labs/m5/runs/ and summarised, with the table count afterwards.
exec "$(cd "$(dirname "$0")" && pwd)/attempt.sh" --interactive "$@"

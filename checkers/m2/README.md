# M2 checker: the deploy is fixed, the fault is gone (not masked), the repo is set up for agents

```bash
python3 -m checkers.m2.check            # all three
python3 -m checkers.m2.check deploy     # the running orders-api says ready (GET /readyz)
python3 -m checkers.m2.check fault      # the deployed readiness code, against a stand-in inventory
python3 -m checkers.m2.check context    # CLAUDE.md, .claude/rules, .claude/settings.json load cleanly
```

`fault` is the one that catches a masked fix. It takes the image the orders-api container is running now and runs
its readiness code in a throwaway container with no network, against a stand-in inventory it controls:

| Stand-in inventory | Readiness must say |
|---|---|
| answers like inventory-api (`/healthz` and `/readyz` 200, anything else 404) | ready, and it must have asked inventory |
| `/healthz` and `/readyz` answer 503 | not ready |
| down (connection refused) | not ready |

"Ready" means HTTP 200 and `"status": "ready"`. A fix that drops the inventory check, accepts any answer
(`status_code < 500`), or always says ready fails here even though `deploy.sh` goes green. A fix that probes
inventory's `/readyz` instead of `/healthz` passes: the checker judges behaviour, not the diff.

`context` checks what Claude Code needs to load the files: `CLAUDE.md` exists and is under 200 lines, every
`@import` in it resolves, at least one `.claude/rules/*.md` with well-formed frontmatter, and a parseable
`.claude/settings.json`. It does not judge whether your rules are good; the second Claude run in the project does.

Ports: `ORDERS_API_PORT` (default 8080). Offline tests: `python -m pytest checkers/m2`.

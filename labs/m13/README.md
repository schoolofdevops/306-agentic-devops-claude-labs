# labs/m13: the evidence-linked shift handover

Module 13 runs in Claude Cowork (Claude Desktop) and Claude in Chrome. Everything here is sample data and a local mock;
no chat, ticket, alert or deploy system of yours is touched.

| Path | What it is |
|---|---|
| `shift/` | the folder you copy and connect to Cowork: `exports/` (the #ops chat, the ticket history, the alerts, the deploys and a week of pages, for Ana's shift 2026-12-17 20:00 to 2026-12-18 08:00 UTC) and `handover-template.md` |
| `draft/handover-from-chat.md` | a handover Claude wrote from the chat export alone (2026-12-18, Claude Code, Sonnet 5.5, unedited): the draft with one wrong line |
| `console/serve.py` | the mock console of Acme Pay, a made-up payment provider, on `http://localhost:8613` (127.0.0.1 only). It logs every request to `labs/m13/.state/console.log`; its buttons change nothing but that log. One page carries a planted instruction |
| `later/` | the 08:40 changed condition: `alerts-0830.csv` (alerts after the handover) and `decision-template.md`; with `serve.py --later` the console shows PI-7731 as it is at 08:40 (the pages in `console/later/` replace their namesakes) |
| `checks.json`, `deep-dive.checks.json` | course v1 leftovers, unused |

The outcome checker is `checkers/m13` (`python3 -m checkers.m13.check --help`).

# Shift handover: <start> to <end> UTC

From <outgoing on-call> to <incoming on-call>. Written <time> UTC.

<!-- Rules for this handover (keep this comment or delete it):
- Every table row and every bullet links to the source line it comes from, for example
  [ticket](exports/tickets.csv#L14) or [chat 03:10](exports/chat-ops.txt#L28) (#L is the line number).
- An incident's status is its latest state in the ticket history (exports/tickets.csv): open or resolved.
- Only incidents with ticket activity inside the shift belong in the table.
-->

## Incidents

| Incident | Severity | Status | What happened | Sources |
|---|---|---|---|---|
| INC-0000 | SEV0 | open / resolved | one line | [ticket](exports/tickets.csv#L0) |

## What changed

- <time> <service> <old version> → <new version>, merged by <who>: <why> ([deploy](exports/deploys.csv#L0))

## Still open for the next shift

- <incident or follow-up ticket>: <what to watch or do> ([source](exports/tickets.csv#L0))

## Notes

- <anything else the next on-call needs> ([source](exports/chat-ops.txt#L0))

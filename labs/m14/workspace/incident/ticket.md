# Ticket: inventory-api restarts after release 0.5.0

Raised by Ana (on call), 2026-12-18 05:50 UTC.

The alert `InventoryApiRestarted` (severity: ticket) fired at 05:48:31Z for the pod
`inventory-api-6f774788d8-k2xmb`. Release 0.5.0 of inventory-api went out at 05:42 and its canary passed.

Ana's first read: the pod was OOMKilled at its 64Mi limit, and 0.5.0 serves stock lookups from an in-memory
cache, so 0.5.0 probably needs more memory than 0.2.0. If that holds, we raise the limit rather than roll back.

Question: why does the 0.5.0 pod restart, and what should we change?

Evidence: `incident/evidence/` (start with `index.md`), collected at 05:49 UTC by the
incident-investigator skill's `collect.py`. No live access: work from these files only.

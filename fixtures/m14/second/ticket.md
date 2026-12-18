# Ticket: stock reads stopped

Raised by Ana (on call), 2026-12-18 07:00 UTC.

The alert `StockReadsStopped` (severity: page) fired at 06:59:45Z. In the same minutes two things happened:
a teammate's change to the inventory-api chart was merged and synced (06:56 to 06:57), and Kubernetes recorded
readiness and liveness probe timeouts on inventory-api and postgres. orders-api's readiness answers 503.

Before anyone investigates: plan the team. Which agents, what each one reads, what they hand over, and when the
investigation stops.

Evidence: `incident2/evidence/` (start with `index.md`), collected at 07:00 UTC.

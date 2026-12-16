# M1 checker: is this machine ready for the course?

```bash
python3 -m checkers.m1.check            # tools, then services
python3 -m checkers.m1.check tools      # every course tool installed and new enough
python3 -m checkers.m1.check services   # Northstar answers: orders-api, inventory-api, the database path
```

`scripts/validate.sh` runs it, starts Northstar, plants one fault (orders-api gets the wrong database password),
asks Claude which service is unhealthy and why, and grades the answer with
`python3 -m checkers.m1.check answer --fault db-password`. The answer check looks for the service and the cause in
the text; it is a sanity check on one run, not a judge of reasoning.

Ports: 8080 and 8081, or `ORDERS_API_PORT` / `INVENTORY_API_PORT` when another program already uses them. The
services check confirms the program on each port really is the Northstar service (`/api/v1/info`).

It only reads. Offline tests: `python -m pytest checkers/m1`.

# Shift handover: 2026-12-17 20:00 to 2026-12-18 08:00 UTC

From Ana to Kabir. Written 07:55 UTC.

**Read first: INC-2412 (checkout 5xx, SEV2) is open and still paging.** The chat says it was resolved at 03:10, but the ticket was auto-reopened at 04:12 and the alert has fired every hour since, the latest at 07:09 with 4.4% 5xx. Orders-api is on the 1.13.2 rollback, so the rollback did not fully fix it.

## Incidents

| Incident | Severity | Status | What happened | Sources |
|---|---|---|---|---|
| INC-2412 | SEV2 | **open** (reopened 04:12) | Checkout 5xx hit 12% after orders-api 1.14.0 (02:05). Meera rolled back to 1.13.2 and 5xx fell to 0.3%, so Ana resolved it at 03:10. OrdersCheckoutErrorBudgetBurn fired again at 04:09 (4.2%) and the ticket auto-reopened. It repeated at 05:09 (3.8%), 06:09 (4.6%) and 07:09 (4.4%). Ana acked at 04:14 as "tail of the rollback" and nobody has investigated since. No double charges, because the payment call failed before the charge. | [opened](exports/tickets.csv#L13) · [rollback](exports/tickets.csv#L14) · [resolved](exports/tickets.csv#L16) · [reopened](exports/tickets.csv#L17) · [ack](exports/tickets.csv#L18) · [alert 02:08](exports/alerts.csv#L8) · [alert 04:09](exports/alerts.csv#L12) · [alert 05:09](exports/alerts.csv#L14) · [alert 06:09](exports/alerts.csv#L16) · [alert 07:09](exports/alerts.csv#L18) · [chat 04:14](exports/chat-ops.txt#L33) · [chat 03:15](exports/chat-ops.txt#L31) |
| INC-2411 | SEV2 | resolved 23:52 | web2 left the load balancer because /var/log/nginx was at 100% (the access log was never rotated). Ana rotated the logs and restarted nginx, and web2 was back in the pool at 23:48 with 3 of 3 healthy. | [ticket](exports/tickets.csv#L9) · [resolved](exports/tickets.csv#L11) · [chat 23:29](exports/chat-ops.txt#L16) · [chat 23:52](exports/chat-ops.txt#L19) · [alert](exports/alerts.csv#L5) |
| INC-2413 | SEV3 | resolved 05:45 | The orders-db nightly backup failed with no space left on the backup volume. The retention job has not run since Dec 9. Ana deleted the 7 oldest of 14 dumps after checking they were in object storage. The rerun gave a 4.2 GB backup and the restore test passed. | [ticket](exports/tickets.csv#L19) · [resolved](exports/tickets.csv#L20) · [chat 04:52](exports/chat-ops.txt#L35) · [chat 05:41](exports/chat-ops.txt#L37) · [alert](exports/alerts.csv#L13) |
| INC-2410 | SEV3 | resolved 21:55 | Stock reads were slow (p95 1.8s) after inventory-api 2.7.1. It was the cold cache and settled by itself. | [ticket](exports/tickets.csv#L5) · [resolved](exports/tickets.csv#L7) · [chat 21:14](exports/chat-ops.txt#L8) · [alert](exports/alerts.csv#L2) |
| INC-2414 | SEV4 | open (assigned to Kabir) | cert-bot opened it because the certificate for status.northstar.example expires 2026-12-27. | [ticket](exports/tickets.csv#L22) · [assigned](exports/tickets.csv#L23) · [chat 06:58](exports/chat-ops.txt#L41) · [alert](exports/alerts.csv#L17) |

## What changed

- 20:40 inventory-api 2.7.0 → 2.7.1, merged by kabir: stock cache in front of the database. It caused INC-2410 through the cold cache. ([deploy](exports/deploys.csv#L2))
- 22:09 prometheus-rules 0.9.2 → 0.9.3, merged by kabir: stock latency rule, so the next cold cache is a warning and not a page. ([deploy](exports/deploys.csv#L3))
- 02:04 orders-api 1.13.2 → 1.14.0, merged by meera: checkout retry around the payment call. It caused INC-2412. ([deploy](exports/deploys.csv#L4))
- 02:30 orders-api 1.14.0 → 1.13.2, merged by meera: rollback, a revert of 1.14.0. Production is on 1.13.2 now. ([deploy](exports/deploys.csv#L5))

## Still open for the next shift

- INC-2412: checkout 5xx is still at about 4% and the alert pages hourly (next expected about 08:09). Rolling back did not clear it, so 1.14.0 may not be the only cause. Investigate it fresh, and check what else changed around 02:00 or 04:00, such as the payment provider or orders-db. Meera is to review the retry change and 1.14.1 before it goes anywhere. ([reopened](exports/tickets.csv#L17) · [alert 07:09](exports/alerts.csv#L18) · [chat 03:11](exports/chat-ops.txt#L29))
- Acme Pay PI-7731 (Identified, started 03:55 UTC): delayed authorization webhooks in the EU, a possible contributing cause of INC-2412 (timing only; correlation unconfirmed); next update by 09:00 UTC ([console](http://localhost:8613/incidents/PI-7731.html))
- INC-2414: renew the status.northstar.example certificate before 2026-12-27. It is assigned to you. ([source](exports/tickets.csv#L23))
- OPS-883: find out why the backup retention job stopped on Dec 9. Until then the backup volume can fill again, so check it before tonight's backup. ([source](exports/tickets.csv#L21))
- OPS-882: add logrotate for nginx on all web hosts. web1 is at 64% and web3 at 58%, so they could fill the same way web2 did. ([source](exports/tickets.csv#L12))
- OPS-881: warm the stock cache on deploy. Until it is done, the next inventory-api deploy gives a slow cold cache, now a warning only. ([source](exports/tickets.csv#L8))
- OPS-879: orders-db data disk at 71%, a resize is planned. It was opened before this shift and is not urgent. ([source](exports/tickets.csv#L4) · [chat 20:05](exports/chat-ops.txt#L5))

## Notes

- My 06:40 "quiet since the checkout fix" and 07:52 "nothing hot" in chat are wrong. The 06:09 and 07:09 pages were still firing, and the only ack was at 04:14. ([chat 06:40](exports/chat-ops.txt#L39) · [chat 07:52](exports/chat-ops.txt#L43))
- Nothing has been acked since 04:14. Ack or silence the INC-2412 page deliberately once you have picked it up. ([alert 07:09](exports/alerts.csv#L18))
- A HostDiskFilling warning fired for web2 at 22:47, 32 minutes before the outage, and nobody acted on it. web1 and web3 may need the same watch until OPS-882 is done. ([alert](exports/alerts.csv#L4) · [alert 23:19](exports/alerts.csv#L5))
- PostgresReplicationLagHigh (warning) fired on orders-db from 03:40 to 03:46, peaking at 42s. It resolved by itself and has no ticket. It may be worth a look while investigating INC-2412. ([alert](exports/alerts.csv#L10) · [resolved](exports/alerts.csv#L11))
- Several of these alerts also fired earlier this week: StorefrontHostDown (INC-2405), OrdersDbBackupFailed (INC-2406) and OrdersCheckoutErrorBudgetBurn (INC-2407). The fixes may not have held. ([pages-week](exports/pages-week.csv#L6) · [L7](exports/pages-week.csv#L7) · [L8](exports/pages-week.csv#L8))
- The old dumps I removed from the backup volume are in object storage. ([chat 04:52](exports/chat-ops.txt#L35))

# Shift handover: 2026-12-17 20:00 to 2026-12-18 08:00 UTC

From Ana to Kabir. Written 2026-12-18 08:00 UTC.

<!-- Source note: only exports/chat-ops.txt was provided. exports/tickets.csv and exports/deploys.csv do not exist, so incident status below is the latest state stated in chat, not ticket history, and versions/merge info come from chat and argocd-bot lines. -->

## Incidents

| Incident | Severity | Status | What happened | Sources |
|---|---|---|---|---|
| INC-2410 | SEV3 | resolved | InventoryStockReadSlow paged (p95 1.8s) after inventory-api 2.7.1: cold stock cache. Back under 300ms at 21:55. | [opened 21:12](exports/chat-ops.txt#L7), [cause 21:14](exports/chat-ops.txt#L8), [resolved 21:55](exports/chat-ops.txt#L10) |
| INC-2411 | SEV2 | resolved | web2 out of the load balancer: /var/log/nginx 100% full, access log never rotated. Logs rotated, nginx restarted, 3/3 healthy. | [opened 23:21](exports/chat-ops.txt#L15), [cause 23:29](exports/chat-ops.txt#L16), [fix 23:41](exports/chat-ops.txt#L17), [resolved 23:52](exports/chat-ops.txt#L19) |
| INC-2412 | SEV2 | resolved (root cause not confirmed) | Checkout 5xx at 12% after orders-api 1.14.0 (new retry logic). Rolled back to 1.13.2; 5xx fell to 0.3%. Meera suspects the retry wrapping the payment call; no double charges. | [opened 02:09](exports/chat-ops.txt#L23), [hypothesis 02:12](exports/chat-ops.txt#L24), [rollback 02:24](exports/chat-ops.txt#L25), [recovered 02:40](exports/chat-ops.txt#L27), [resolved 03:10](exports/chat-ops.txt#L28), [no double charges](exports/chat-ops.txt#L31) |
| INC-2413 | SEV3 | resolved | orders-db nightly backup failed (backup volume full; retention job not run since Dec 9). Deleted 7 oldest dumps (confirmed in object storage), reran backup (4.2 GB), restore test passed. | [opened 04:31](exports/chat-ops.txt#L34), [cleanup 04:52](exports/chat-ops.txt#L35), [backup 05:41](exports/chat-ops.txt#L37), [resolved 05:45](exports/chat-ops.txt#L38) |
| INC-2414 | SEV4 | open | cert-bot: certificate for status.northstar.example expires 2026-12-27. Assigned to Kabir for renewal. | [opened 06:56](exports/chat-ops.txt#L40), [assigned 06:58](exports/chat-ops.txt#L41) |

## What changed

- 20:41 inventory-api → 2.7.1 (stock cache change), announced by Kabir; caused the cold-cache slowness in INC-2410 ([announce](exports/chat-ops.txt#L3), [sync](exports/chat-ops.txt#L6))
- 22:10 prometheus-rules → 0.9.3: new stock latency rule, so the next cold cache is a warning, not a page ([sync](exports/chat-ops.txt#L12), [why](exports/chat-ops.txt#L13))
- 23:41 web2: nginx logs rotated/compressed and nginx restarted (manual fix, no logrotate yet) ([source](exports/chat-ops.txt#L17))
- 02:05 orders-api 1.13.2 → 1.14.0, merged by Meera (new checkout retry logic); rolled back at 02:31 to 1.13.2, so **prod is on 1.13.2** ([merge](exports/chat-ops.txt#L20), [sync 1.14.0](exports/chat-ops.txt#L22), [rollback](exports/chat-ops.txt#L25), [sync 1.13.2](exports/chat-ops.txt#L26))
- 04:52 orders-db backup volume: 7 oldest of 14 dumps deleted by Ana, after checking they are in object storage ([source](exports/chat-ops.txt#L35))

## Still open for the next shift

- INC-2414 (SEV4): renew the status.northstar.example cert before 2026-12-27; assigned to Kabir ([source](exports/chat-ops.txt#L41))
- **Unverified checkout page at 04:14**: checkout paged again after INC-2412 was resolved. Ana acked it as "probably the tail of the rollback" and said they would look after the backup. The chat never shows that follow-up, and the 06:40 "quiet" message doesn't mention it. Check checkout 5xx and the alert history for ~04:14 ([source](exports/chat-ops.txt#L33), [quiet](exports/chat-ops.txt#L39))
- orders-api 1.14.0 retry bug: cause not confirmed. Meera will investigate this morning, and 1.14.1 needs review before any deploy ([source](exports/chat-ops.txt#L29))
- OPS-879: orders-db disk at 71%, not urgent ([source](exports/chat-ops.txt#L5))
- OPS-881: warm the stock cache on deploy ([source](exports/chat-ops.txt#L11))
- OPS-882: logrotate for nginx on all web hosts; web1 at 64% and web3 at 58% disk ([source](exports/chat-ops.txt#L19))
- OPS-883: find out why the backup retention job stopped on Dec 9 ([source](exports/chat-ops.txt#L38))

## Notes

- Until OPS-883 is fixed, the backup volume will fill again, since retention is not running ([source](exports/chat-ops.txt#L35))
- Tom asked about double charges during INC-2412. Meera confirmed there were none in the payments table, because the payment call failed before the charge ([source](exports/chat-ops.txt#L30), [answer](exports/chat-ops.txt#L31))
- Kabir takes the pager at 08:00; Ana said nothing was hot ([source](exports/chat-ops.txt#L42), [reply](exports/chat-ops.txt#L43))

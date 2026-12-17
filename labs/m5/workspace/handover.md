# On-call handover, Tuesday 16 December, 18:00

- orders-api healthy all day. One deploy at 14:10 (1.4.2), no errors after it.
- Pending orders at 18:00: 19, most of them PROD-012, waiting on an inventory sync. Should clear overnight.
- Failed orders today: 3, all card declines. Nothing to do.
- Inventory sync runs every 30 minutes; the 17:30 run was slow (4 min) but finished.

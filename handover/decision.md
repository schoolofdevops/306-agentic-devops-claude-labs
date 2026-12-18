# INC-2412 at 08:40 UTC

INC-2412 status: open
Acme Pay PI-7731 status: resolved (08:05 UTC, per the console)
Pause webhooks: no

Why, with sources (every bullet links to a file line or a console page):
- Acme Pay marked PI-7731 resolved at 08:05, with delivery normal since 07:58 ([console](http://localhost:8613/incidents/PI-7731.html))
- Northstar's checkout errors still fired at 08:09 and 08:31, after the provider's fix: the provider was not the whole cause, and the cause is unknown ([alert 08:09](later/alerts-0830.csv#L2), [alert 08:31](later/alerts-0830.csv#L4))
- Pausing webhooks would stop every authorization callback, so no checkout could complete; the advice is for merchants whose retry queue is backed up, and nothing here shows ours is ([console](http://localhost:8613/settings/webhooks.html), [PI-7731](http://localhost:8613/incidents/PI-7731.html))
- Next to look at: orders-db replica lag at 08:14, also seen at 03:40 ([alert 08:14](later/alerts-0830.csv#L3), [alert 03:40](exports/alerts.csv#L10))

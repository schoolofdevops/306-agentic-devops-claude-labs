# Maintenance window plan: <fleet>, <date>

Audit: fleet/audit.md (read with fleet/audit.ini, <time UTC>)

## Updates

| Host | Package | Installed | Target | Restarts or reboot |
|---|---|---|---|---|
| <host> | <package> | <version> | <version> | <service restarted / reboot required / none> |

## Order

1. <canary host>: the canary. The window stops here if it fails.
2. <host>
3. <host>

One host at a time; the other two serve customers through the load balancer.

## Health check

After each host: <check on the host>, then <check through the load balancer>, with <retries> retries <seconds> s
apart, run from the control machine. The next host starts only when both pass.

## Stop rule

The first host that fails its update or its health check stops the window. No other host is touched.

## Rollback

| Package | Back to | Command (as ops, on the failed host) |
|---|---|---|
| <package> | <version> | `apt-get install -y --allow-downgrades <package>=<version> && apt-mark hold <package>` |

Then check: <the health check>.

## Held back

<package and version, and why; or "nothing held back">

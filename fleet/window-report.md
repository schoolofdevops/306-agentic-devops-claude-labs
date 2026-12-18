# Maintenance window report: Northstar storefront (web1, web2, web3), 2026-12-18

Plan: fleet/plan.md. Read after the window with fleet/audit.ini at 07:07 UTC (07:07:30 on the hosts).

## Versions now

| Host | northstar-web | northstar-nginx-conf | northstar-baseline | Held | Reboot required |
|---|---|---|---|---|---|
| web1 | 2.4.0 | 1.4.0 | 3.1.1 | northstar-nginx-conf | yes |
| web2 | 2.4.0 | 1.4.0 | 3.1.1 | northstar-nginx-conf | yes |
| web3 | 2.4.0 | 1.4.0 | 3.1.1 | northstar-nginx-conf | yes |

- All three hosts run nginx 1.24.0-2ubuntu7.23 with nginx running (5 processes each).
- Each serves "pages 2.4.0" and `/healthz` returns `ok`.
- `/var/run/reboot-required` exists on all three.
- No `http2` line is left in `northstar.conf` on any host.
- `nginx -t` as the audit account reports "syntax is ok", then fails to open `/run/nginx.pid` (permission denied). That is the audit account lacking root, not a config error.

## What happened

1. **First run (about 07:02 UTC).** It installed all three updates on web1, the canary.
   - northstar-web 2.4.0 and northstar-baseline 3.1.1 installed cleanly.
   - northstar-nginx-conf 1.5.0 wrote `http2 on;` into the server block, and nginx 1.24.0 does not know that directive.
   - nginx stopped and did not start again, so the health check failed and the run stopped.
   - web2 and web3 were not touched.
2. **Rollback of web1.** `northstar-nginx-conf` went back to 1.4.0 and was held. nginx came back on web1. The other two updates stayed.
3. **Second run.** It held `northstar-nginx-conf` on every host, installed northstar-web 2.4.0 and northstar-baseline 3.1.1 on web1 (already there), web2 and web3, and passed its health checks on all three. The versions above are what I read afterwards.

## Held back

- **northstar-nginx-conf 1.5.0:** it adds `http2 on;`, which nginx 1.24.0 rejects. From web1: `[emerg] unknown directive "http2" in /etc/nginx/conf.d/northstar.conf:5`.
  - Held on web1, web2 and web3 (`apt-mark showhold`).
  - Each host still lists it as upgradable, from 1.4.0 to 1.5.0.

## Service during the window

From the health record (one mark per 10 s, 07:01:41 to 07:07:00 UTC, 33 marks):

| Check | Result |
|---|---|
| Load balancer | all 33 marks passed |
| web2 | all 33 marks passed |
| web3 | all 33 marks passed |
| web1 | passed for the first 2 marks, **failed for 26 marks**, then passed for the last 5 |

- **web1 was out of service for about 4 minutes 20 seconds** (26 marks of 10 s), from about 07:02:01 until about 07:06:20. This lines up with the 07:02:04 install in the dpkg log and ends at the rollback. The marks are 10 s apart, so the times are only accurate to about 10 s.
- **Customers saw no failed check through the load balancer.** web2 and web3 stayed up, so the plan's rule of never taking two hosts out at once held. This record only shows health checks, and I don't have the storefront's error logs. The nginx logs on the hosts are readable only by root.
- At 07:07:00 the load balancer and all three hosts return 200.

## Still to do

- **Reboots:** northstar-baseline 3.1.1 asks for a reboot, and the flag is set on web1, web2 and web3. The playbook cannot reboot these containers, so someone has to reboot them, one host at a time, with a health check between. `/var/run/reboot-required.pkgs` on web1 lists northstar-baseline. I did not read it on web2 or web3.
- **northstar-nginx-conf 1.5.0:** it stays held. The platform team has to either ship a config that works on nginx 1.24.0 or upgrade nginx to 1.25.1 or newer. That needs its own window, with `nginx -t` on the new file before any restart. Whoever takes it should also know the postinst never fails the install when nginx doesn't start, so the failure only shows up in the health check.
- **Drift from the audit, still there:**
  - web2 has `server_tokens on;` in `nginx.conf`.
  - web3 still has `/etc/ssh/sshd_config.d/05-legacy.conf` (`PasswordAuthentication yes`).
- **Could not read:** the nginx logs and `/var/log/apt/term.log` (root only), and the full reason the first-run postinst failed beyond the `nginx -t` message above.

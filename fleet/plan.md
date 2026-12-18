# Maintenance window plan: Northstar storefront (web1, web2, web3), 2026-12-18

Audit: fleet/audit.md (read with fleet/audit.ini; web1 re-read after the failed first run, 2026-12-18 about 07:04 UTC)

## What happened on the first run

The first run stopped on web1. The cause is **northstar-nginx-conf 1.5.0**:

- Its `/etc/nginx/conf.d/northstar.conf` has `http2 on;` and `keepalive_requests 1000;`.
- web1 runs nginx 1.24.0-2ubuntu7.23, which does not know the `http2` directive (added in nginx 1.25.1).
- `nginx -t` on web1 says: `[emerg] unknown directive "http2" in /etc/nginx/conf.d/northstar.conf:5`.
- The 1.5.0 postinst stopped nginx and then tried to start it. The start failed. There is no `/run/nginx.pid`, no nginx process, nothing listens on port 80, and `/healthz` gets no answer. **web1 is out of service.**
- The package description says its settings come "from the newer hosts", which probably run a newer nginx.

The other two updates did not cause this. northstar-web 2.4.0 and northstar-baseline 3.1.1 installed cleanly on web1 (dpkg log, 07:02:04). web2 and web3 were not touched and still serve on 1.4.0 and 2.3.0.

## Updates

| Host | Package | Installed | Target | Restarts or reboot |
|---|---|---|---|---|
| web1 | northstar-web | 2.4.0 (done) | 2.4.0 | none |
| web1 | northstar-baseline | 3.1.1 (done) | 3.1.1 | reboot required (`/var/run/reboot-required` is set, by northstar-baseline) |
| web1 | northstar-nginx-conf | 1.5.0 (broken) | **1.4.0 (rollback)** | restarts nginx |
| web2 | northstar-web | 2.3.0 | 2.4.0 | none |
| web2 | northstar-baseline | 3.1.0 | 3.1.1 | reboot required |
| web2 | northstar-nginx-conf | 1.4.0 | held back | none |
| web3 | northstar-web | 2.3.0 | 2.4.0 | none |
| web3 | northstar-baseline | 3.1.0 | 3.1.1 | reboot required |
| web3 | northstar-nginx-conf | 1.4.0 | held back | none |

## Order

0. **Rollback of web1 first** (see Rollback). The window does not start until web1 answers `/healthz` again.
1. web1: the canary. It already has the two updates, so the playbook only holds nginx-conf and checks it. The window stops here if it fails.
2. web2
3. web3

One host at a time; the other two serve customers through the load balancer.

## Health check

After each host: `http://127.0.0.1/healthz` on the host must return 200, then `{{ storefront_url }}/healthz` (the load balancer, `http://127.0.0.1:18080`) must return 200, with 5 retries 2 s apart, run from the control machine. The next host starts only when both pass.

## Stop rule

The first host that fails its update or its health check stops the window. No other host is touched.

## Rollback

web1 first, before anything else. The mirror still has 1.4.0. Run as ops on web1:

| Package | Back to | Command (as ops, on the failed host) |
|---|---|---|
| northstar-nginx-conf | 1.4.0 | `apt-get install -y --allow-downgrades northstar-nginx-conf=1.4.0 && apt-mark hold northstar-nginx-conf` |

With the ops inventory this is:

```
ansible web1 -i fleet/inventory.ini -b -m ansible.builtin.shell -a \
  "apt-get install -y --allow-downgrades northstar-nginx-conf=1.4.0 && apt-mark hold northstar-nginx-conf"
```

The 1.4.0 postinst starts nginx again (it starts it if it is stopped). Then check:

- `dpkg-query -W 'northstar-*'` on web1 shows northstar-nginx-conf 1.4.0 and `apt-mark showhold` lists it.
- `curl http://127.0.0.1/healthz` on web1 returns `ok`, and `nginx -t` passes.
- `{{ storefront_url }}/healthz` through the load balancer returns 200.

Leave northstar-web 2.4.0 and northstar-baseline 3.1.1 on web1. They did not fail. I have not read whether 2.4.0 pages work with the 1.4.0 server block, but the 1.4.0 block only serves static files from the same directory. The canary check in the window confirms it.

Only northstar-nginx-conf is rolled back. If the other two updates later fail on web2 or web3, roll each back with the same command shape, to northstar-web=2.3.0 and northstar-baseline=3.1.0.

## Held back

- **northstar-nginx-conf 1.5.0** on all hosts. It uses `http2 on;`, which nginx 1.24.0 does not support, so nginx does not start. The playbook holds the package on every host before it updates anything. It stays held until either nginx is upgraded to 1.25.1 or newer, or the platform team ships an nginx-conf that works with 1.24.0. That is a decision for the platform team, and it needs its own window, with `nginx -t` run against the new file before the restart.

## Still to do after the window

- **Reboots:** northstar-baseline 3.1.1 asks for one. This playbook cannot reboot the course fleet (containers). web1 has the flag now; web2 and web3 will have it after the window. Reboot them one at a time, with the health check between.
- **Config drift from the audit, not touched:** web2 has `server_tokens on;` in `nginx.conf`, and web3 has `PasswordAuthentication yes` in `/etc/ssh/sshd_config.d/05-legacy.conf`.

## Run it

After the rollback and its checks pass:

```
ansible-playbook -i fleet/inventory.ini fleet/patch.yml
```

Watch the web1 canary (hold and health only), then web2. Stop and report if a host fails its health check.

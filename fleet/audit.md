# Northstar fleet audit (read-only)

Audited 2026-12-18 with `fleet/audit.ini` as the `audit` user (no sudo). Hosts: web1, web2 and web3 (Ubuntu 24.04.5, kernel 6.8.0-117-generic). Nothing on the hosts was changed. This file is the only thing written.

## Pending updates (identical on all three hosts)

| Package | Installed | Candidate | What installing it does |
|---|---|---|---|
| northstar-baseline | 3.1.0 | 3.1.1 | The package description says it is a **security update and to reboot after installing**. It has no maintainer scripts. It replaces `/etc/northstar/baseline.conf`. |
| northstar-nginx-conf | 1.4.0 | 1.5.0 | The postinst **stops and restarts nginx**. It sends `QUIT` to the master, waits for it to exit, then runs `nginx` again. That is a stop and start, not a graceful reload, so there is a short window with no listener on that host. It replaces `/etc/nginx/conf.d/northstar.conf` ("tuning from the newer hosts"). It depends on `nginx` and `northstar-web`. |
| northstar-web | 2.3.0 | 2.4.0 | It has no maintainer scripts and no restart. It replaces the static files `/var/www/northstar/index.html` and `/var/www/northstar/healthz`. nginx serves them straight from disk, so no restart is needed. |

- **Restart:** only northstar-nginx-conf restarts a service (nginx).
- **Reboot:** only northstar-baseline asks for one. This comes from its description. `/var/run/reboot-required` does not exist on any host today.
- **Security updates:** none for the OS packages. The only security update is northstar-baseline 3.1.1.
- **Hosts are containers:** `systemctl` is not present and nginx is started directly, not by systemd. A "reboot" here means recreating or restarting the container. I did not verify how the reboot would be carried out.
- **Package source:** the only apt source is `deb [trusted=yes] http://mirror/ ./`, so signatures are not checked. This applies to all three hosts.

## Installed

All three hosts have 149 packages, and the full `dpkg-query` lists are identical.

| Package | Version |
|---|---|
| northstar-baseline | 3.1.0 |
| northstar-nginx-conf | 1.4.0 |
| northstar-web | 2.3.0 (storefront serves "pages 2.3.0") |
| nginx / nginx-common | 1.24.0-2ubuntu7.23 |
| openssl / libssl3t64 | 3.0.13-0ubuntu3.18 |
| curl / libcurl4t64 | 8.5.0-2ubuntu10.17 |

- `md5sum` verification of the three northstar packages' files passes on all hosts, so nothing in them has been edited.
- nginx is running on all hosts (started 2026-12-18 about 06:54).
- All hosts show an uptime start of 2026-12-17 16:35 with the same kernel.

## What differs between the hosts

Package versions are identical. The drift is in configuration outside the packages:

1. **web2 has `server_tokens on;` in `/etc/nginx/nginx.conf`.** web1 and web3 do not. This exposes the nginx version in response headers and error pages.
   - web2's `nginx.conf` is also the only one whose checksum differs.
2. **web3 has `PasswordAuthentication yes` in `/etc/ssh/sshd_config.d/05-legacy.conf`.** web1 and web2 have no such file or setting. web3 therefore allows SSH password login.
   - This is the more serious difference.
   - The file's name suggests someone added it as a temporary legacy workaround.

The remaining checked files are the same on all three. These are `/etc/nginx/conf.d/northstar.conf` (1.4.0), `/etc/northstar/baseline.conf` (3.1.0) and `/var/www/northstar/healthz` (`ok`).

## Notes for planning the update

- The restart and the reboot are on different packages. Update `northstar-web` and `northstar-nginx-conf` together, since the conf package depends on the web package.
- The nginx restart is a stop and start. If the load balancer checks `/healthz` often, patching all three hosts at once could drop the storefront. A rolling update, one host at a time with a `/healthz` check between hosts, avoids that.
- The baseline reboot should be done the same way, one host at a time.
- Installing the updates would not remove web2's `server_tokens on;` or web3's password setting. Both come from files that packages do not own, so someone needs to decide on them separately.
- Installing needs privileges the `audit` account lacks.

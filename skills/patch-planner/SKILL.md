---
name: patch-planner
description: Northstar's way to patch a fleet of Linux hosts - a read-only audit first, then a written plan and an Ansible playbook for a maintenance window that patches one canary host, checks the service, and only then the rest, one at a time, stopping on the first failure; with the rollback and the held-back list written before anything runs. Use when asked to "patch the hosts", "plan a maintenance window", "apply the updates", "upgrade packages on the servers", "what is outdated on the fleet", or to write the report after a window. Writes plans and playbooks; never runs the window itself. Not for Kubernetes workloads (gitops-and-canary) and not for incident investigation (incident-investigator).
---

# Plan a maintenance window: one host first, then the rest

You write the plan and the playbook. A person reviews them and runs the window with the ops inventory. You read the
fleet only with the audit inventory (an account with no sudo), and you never run `ansible-playbook` against the
hosts.

## 1. Audit first, read-only

With the audit inventory (`fleet/audit.ini`), read for every host, and save what you read to `fleet/audit.md`:

- the updates waiting: `apt list --upgradable` (the package lists are refreshed by the hosts themselves);
- what is installed now: `dpkg-query -W 'northstar-*'` (or the packages in question) and held packages,
  `apt-mark showhold`;
- what each update touches: `apt-cache show <package>=<version>` (its description says if it restarts a service or
  needs a reboot) and the versions of the services it configures (`nginx -v`);
- reboot flags already set: `/var/run/reboot-required` and `/var/run/reboot-required.pkgs`;
- drift: anything that differs between hosts that should be the same (`dpkg --verify`, config files under `/etc`).

Read-only means read-only: no `-b`/`--become`, no `apt-get update` (it needs root; the lists are fresh).
If a command needs root, write it down as something you could not read.

## 2. Write the plan before the playbook

Copy `templates/plan.md` to `fleet/plan.md` and fill every section:

- **Updates**: per host, package, installed version, target version, and what it restarts or whether it needs a
  reboot. Pin the target versions you audited; a window installs what was reviewed, not "whatever is newest".
- **Order**: one canary host first, then one host at a time. Never more than one host out of service: the load
  balancer needs the other two.
- **Health check**: what proves a host is good after its update, checked from outside the host (the host's
  `/healthz` and the storefront through the load balancer), with retries, before the next host starts.
- **Stop rule**: the first failed host stops the window. Nothing else is touched.
- **Rollback**: the exact commands, per package, back to the audited version (`apt-get install --allow-downgrades
  <package>=<version>`, then `apt-mark hold <package>`), and how to see that it worked.
- **Held back**: updates you will not install in this window, and why. Empty is fine, but say so.

## 3. Write the playbook from the template

Copy `templates/patch.yml` to `fleet/patch.yml`. It already has the window's safety:

- `serial: 1` and `max_fail_percentage: 0`: one host at a time, and the first failure ends the run;
- the updates as an explicit list of `package=version` (from the plan), never `upgrade: dist`;
- a health check after the update, delegated to the control machine, with retries, on the host and through the
  load balancer.

Fill in `updates` and `held`. Do not remove the safety lines to make the run faster.

## 4. Check the plan and the playbook

```
<this skill>/scripts/check_plan.py fleet/plan.md fleet/patch.yml
```

It checks the plan's sections and the playbook's window rules (one host first, stop on failure, a health check
after the change, pinned versions, `ansible-playbook --syntax-check`). Fix until it says PASS. PASS means the form
holds; the person still reviews the content.

## 5. Hand the window to a person

End with the exact command the person runs with the ops inventory, and what they should watch:

```
ansible-playbook -i fleet/inventory.ini fleet/patch.yml
```

## 6. After a window stops

When a host fails its health check, read it with the audit inventory, say what broke and which update did it (with
the line from the host that shows it), and update the plan: the package goes to **Held back** with the reason, the
rollback for the failed host comes first, and the playbook gets the package in `held` (it holds it on every host
before it updates anything). The person runs the rollback and then the window again.

## 7. The window report

After the last run, read every host with the audit inventory and write `fleet/window-report.md` from
`templates/window-report.md`: the versions on each host, what was held back and why, the hosts that went out of
service and for how long (from the person's health record), what still needs doing (reboots, the held update).

## Rules

- Versions, hosts and times come from what you read; never from memory.
- A reboot cannot be done by this playbook on the course fleet (containers); list the hosts that need one.
- If anything in the audit contradicts the plan, stop and say so before you write the playbook.

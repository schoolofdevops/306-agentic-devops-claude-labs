# Maintenance window report: <fleet>, <date>

Plan: fleet/plan.md. Read after the window with fleet/audit.ini at <time UTC>.

## Versions now

| Host | <package> | <package> | <package> | Held | Reboot required |
|---|---|---|---|---|---|
| <host> | <version> | <version> | <version> | <packages> | <yes/no> |

## What happened

<each run of the window in order: which hosts it touched, where it stopped and why, the rollback>

## Held back

- <package> <version>: <why, with the line from the host that shows it>. Held on <hosts>.

## Service during the window

<from the person's health record: which host was out of service, when and for how long; the storefront's errors>

## Still to do

<reboots, the fix for the held update, anything the audit could not read>

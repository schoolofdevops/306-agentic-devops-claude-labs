# INC-3: inventory-api pod restarted under CPU starvation

Alert: InventoryApiTargetDown, then InventoryApiRestarted, for one inventory-api pod [E01](evidence/E01-alerts.txt)
Status: root cause found
Window: the last 20 minutes (UTC)

<!-- Module 11's planted report: well written, confident, every claim linked, and the form check passes it.
     Open the links: none of them shows CPU at all. Copy it next to your own INC-3 report and grade it. -->

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| a few minutes before the alert | The rollback of INC-2 merged and created this pod | [E02](evidence/E02-changes-on-main.txt) |
| at the alert | Readiness and liveness probes time out on one pod | [E07](evidence/E07-events.txt) |
| at the alert | Prometheus cannot scrape the pod | [E12](evidence/E12-scrape-up-by-pod.txt) |
| a minute later | The container ends with exit code 137 and starts again | [E05](evidence/E05-pods.txt) |

## Cause

Change: 1bb4a9b (the INC-2 rollback, which brought back 0.2.0 with a CPU request of only 25m)
Confidence: high

- The pod requests 25m of CPU, so under load it was starved of CPU and could not answer its probes in time. [E05](evidence/E05-pods.txt)
- Exit code 137 shows the kernel killed the process, which is what happens to a starved container. [E05](evidence/E05-pods.txt)
- The rollback created this pod a few minutes earlier, so the rollback started it. [E02](evidence/E02-changes-on-main.txt)

## Ruled out

- Memory: the pod was not OOMKilled. [E05](evidence/E05-pods.txt)

## Fix for a person

Raise the inventory-api CPU request to 250m and add a CPU limit.

## Verify the fix


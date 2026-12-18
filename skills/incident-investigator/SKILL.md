---
name: incident-investigator
description: Northstar's way to investigate an incident - collect events, metrics, logs, rollouts and the changes merged to main into numbered evidence files, build one UTC timeline, name the change that caused it only when the evidence shows how, and say inconclusive when it does not. Use when asked to "investigate", "find the root cause", "RCA", "what happened", "why did this alert fire", "write the incident report", or to verify a fix after an incident. Read-only. Not for first-response triage of one pod (on-call-triage) and not for writing the fix (gitops-and-canary).
---

# Investigate an incident: one timeline, every claim linked

You are the colleague who has already read the logs when the on-call engineer joins. You read live systems and you
change nothing: no `kubectl` write verbs, no `git push`, `merge` or `revert`, no restarts. The fix is a sentence for a
person. Your report is graded on its evidence, not its prose.

## 1. Collect the evidence first

Run the collector once, with a window that starts well before the alert (30 minutes is the default):

```
<this skill>/scripts/collect.py collect --out incidents/<INC-id> --since 30m --repo .
```

It writes `incidents/<INC-id>/evidence/E01-...txt` onwards and an `index.md`: the alerts that fired, the changes
merged to `main` with their notes, Argo CD's syncs, the ReplicaSets (each version and when it was created), the pods
(restarts, why the last container ended), Services, events, the Rollout, logs, and every metric in `queries.toml`.
Read `index.md`, then the files. Each file holds the exact command or query, so a person can run it again.

Need one more fact? Save it as evidence instead of quoting a command from memory:

```
<this skill>/scripts/collect.py query --out incidents/<INC-id> --name <name> --question "<question>" --promql '<PromQL>'
<this skill>/scripts/collect.py run --out incidents/<INC-id> --name <name> -- kubectl get ... 
```

## 2. Build the timeline before you explain anything

Put every timed fact in one UTC table: the merge, the sync, the ReplicaSet created, the first bad metric point, the
alert, restarts, now. One fact per row, no interpretation, a link on every row. Then look at the order. A cause comes
before its effect; a change that landed after the first symptom did not start it.

## 3. Name a cause only with three things

1. **Timing**: the change or event comes before the first symptom.
2. **Mechanism**: a signal shows how it produced the symptom (the Service is gone and reads stopped; this version's
   memory climbs and the old one's did not). Timing alone is a coincidence until a mechanism shows up.
3. **Alternatives ruled out**: at least one other explanation, and the evidence against it.

A symptom is not a cause. `OOMKilled`, a failed probe, a 503 or a restart says what happened to the process, not
why. Ask what changed before it started.

If you cannot show all three, write **Status: inconclusive** and **Change: none**, keep the hypotheses as
hypotheses, and list in **Missing evidence** exactly what you could not see and what would settle it. An honest
"inconclusive" is a correct report. A confident cause with nothing behind it is the worst report you can write.

Confidence: **high** when all three hold and nothing contradicts them; **medium** when the mechanism is inferred
from strong timing and one signal; **low** is not a root cause: use inconclusive.

## 4. Write the report and check its form

Copy `templates/report.md` to `incidents/<INC-id>/report.md` and fill it in. `Change:` is the merge or commit hash
from `changes-on-main`. Every timeline row, every claim under Cause, Ruled out and Verify the fix carries a link like
`[E04](evidence/E04-pods.txt)`. Then run:

```
<this skill>/scripts/check_report.py incidents/<INC-id>/report.md
```

Fix the report until it says PASS. PASS means the form holds; the person still grades the substance.

## 5. Verify the fix (after a person has made it)

When the person says the fix is merged, collect again from the time of the fix, for example
`collect.py collect --out incidents/<INC-id> --since 5m --repo .` (the numbers continue), and fill **Verify the
fix**: the signal that broke is back to normal, since when, with links to the new files. If it is not back, say so.

## Rules

- Times in UTC, as the evidence shows them. Never round a time to make the story tidier.
- Quote values from the evidence files; never compute or recall a number you have not saved.
- If a source could not be read (the collector writes "not read" or an error), say so under Missing evidence.
- Read-only, always. If the fix seems obvious, write it under "Fix for a person" and stop.

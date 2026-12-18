# INC-<n>: <what customers or the on-call engineer noticed, in one line>

Alert: <alert name, the time it started firing (UTC)>
Status: <root cause found | inconclusive>
Window: <from> to <to> (UTC)

## Timeline (UTC)

| Time | What happened | Evidence |
|---|---|---|
| <HH:MM:SSZ> | <one fact, no interpretation> | [E02](evidence/E02-changes-on-main.txt) |

## Cause

Change: <the commit or merge hash that started it, or none>
Confidence: <high | medium | low>

- <claim, with the link that proves it> [E05](evidence/E05-pods.txt)

## Ruled out

- <another explanation>: <why the evidence rules it out> [E06](evidence/E06-services.txt)

## Missing evidence

- <what you could not see, and what would settle it>

## Fix for a person

<the change a person should make, as a sentence; you change nothing>

## Verify the fix

<left empty until the person has fixed it; then claims with links to evidence collected after the fix>

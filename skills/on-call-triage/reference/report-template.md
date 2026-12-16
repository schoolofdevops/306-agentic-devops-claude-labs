# Triage report format

Write exactly this, in this order. Keep each section to one to three lines. The first line is the
headline someone reads on a phone.

```
TRIAGE: <service with the symptom> · <cause name from causes.md> · <window end time, UTC>
1. Probes: <service /healthz code, /readyz code and the failing check, for both services>
2. Errors in the window: <the script's numbers, quoted: requests, 5xx, share in percent, retries>
3. What changed: <versions from info.txt; a new version or a restart, or "nothing seen">
4. Logs: <the first error line that explains the failure, quoted>
5. Cause: <cause name>: <one sentence why this row and not another>
6. Not checked: <what this evidence cannot show>
7. Next step for a person: <one action a person should take; you do not take it>
```

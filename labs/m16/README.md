# Module 16: the alert responder

- `platform.sh`: the workspace (`init`), the stack the alert comes from (`up`, `down`, `break`), alerts sent by hand
  (`storm`, `alert`, `send`), the local remote's pull requests (`prs`, `review`, `merge`, `close`) and `status`.
- `workspace/platform/`: the platform repository `init` puts on the remote: inventory-api's settings, the alert rule,
  Alertmanager's webhook to the responder, a runbook, the config tests.
- `workspace/responder/`: the starter service (Claude Agent SDK, Python). It has alert text as data, a time limit, a
  kill switch, a path check and the post-merge check; one run per incident is what the learner adds.
- `hooks/`: the remote's branch protection (`pre-receive`) and the hook that records a pull request for every pushed
  `responder/` branch (`post-receive`).
- Checker: `python3 -m checkers.m16.check storm|injection|guards|fix|all` (tests: `python3 -m pytest checkers/m16`).
- Alert payloads: `fixtures/m16/` (`storm.json`, `injected.json`).

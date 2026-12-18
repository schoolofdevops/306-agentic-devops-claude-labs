# Module 18 reference result (route 1)

- `relay/`: relay after the four layers from the skills pack, as the rehearsal left it on 2026-12-18 (the branch
  `ship-worker-canary`: images and charts, metrics and objectives with a Compose stack, the CI pipeline with its two
  application fixes, and the worker as an Argo Rollouts canary). Files only, no history. The canary's change note says
  not to merge it until a change that reclaims stale `relay:processing:<worker>` entries exists; that change was not
  written.
- `route1/`: the closing documents: `pack-session.toml` (the operating contract, Module 17's schema), `plan-30-days.md`,
  `demo.md`.
- `../skills/`: the two skills fixed in the capstone and the pack manifest at 0.10.0; see `skills/CHANGELOG.md`.

`python3 -m checkers.m18.check scorecard --repo <a copy of relay/ as a Git repository>` judges it (the `observe` and
`pipeline` lines need their live runs first).

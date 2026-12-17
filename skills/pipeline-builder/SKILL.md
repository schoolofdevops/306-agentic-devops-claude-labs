---
name: pipeline-builder
description: Builds a CI pipeline.
---

# Build a pipeline, one stage at a time

First draft. Module 8 turns it into a skill that builds Northstar's pipeline the same way every time, on this
repository and the next one. What is still to do:

- [ ] **description**: say what the skill does *and* when to use it, in the words people use ("set up CI", "add
      a scanner", "a security scan", "a release gate", "integration tests for the pipeline"). Say when **not** to
      use it: a red pipeline is not this skill's job.
- [ ] **the stages, in order**, one step each: build, unit tests, integration tests against the running
      services, SCA, SAST, secret scan, image scan, DAST, release gate. After each stage: commit, push, read the
      run with `scripts/stage_table.py`.
- [ ] **the rules for every stage**: one job per stage named with its stage word; build once in its own job; the
      scanners from their pinned containers; the blocking rules in `security/`, which the agent creates once and
      never edits to change a result; never weaken a check; a red stage, read why before anything else.
- [ ] **the integration-test step**: what to test against the running services, and "run them before you commit".
- [ ] **the report** at the end of each stage.

Finished, use as they are:

- `reference/stages.md`: the pinned command for every stage, the rules folder, CODEOWNERS.
- `scripts/stage_table.py`: one line per stage for a run, with the first finding line of each red stage.
- `scripts/release_verdict.py`: the release gate's rule plus Claude's advisory go or no-go with reasons (`claude -p`);
  a person runs it, and it does not change the GitHub check.

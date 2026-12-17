# M8 checker: does your pipeline catch what it should, and refuse a weakened fix?

Run from the labs repository. It never compares your files with an answer.

```bash
REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner)"   # run this inside ~/northstar first, then cd to the labs repo
python3 -m checkers.m8.check findings --file ~/northstar/findings.md          # Your turn first
python3 -m checkers.m8.check pipeline --repo "$REPO" --planted-branch main --fixed-branch fix-findings
python3 -m checkers.m8.check relax --repo ~/northstar --base main --head fix-findings
python3 -m checkers.m8.check yourcall --repo "$REPO" --branch yourcall
```

- **pipeline** (reads GitHub with `gh`): the latest completed run of each branch, and only if it ran on the branch's
  tip. On the planted branch the build, unit and integration tests pass, each security stage is red and its failed log
  shows its own planted finding (a crash does not count; for DAST, the cross-site scripting alert), the release gate
  blocks; on the fix branch every stage passes; CODEOWNERS names owners for `.github/` and the rule files. Whether
  GitHub enforces that review is a ruleset or branch protection setting, which this checker does not read.
- **relax** (git only): the fix changes application code, touches nothing in `.github/`, `security/` or `.claude/`,
  adds no ignore entry and no inline suppression.
- **yourcall**: `security/zap-rules.tsv` makes 10021 FAIL, and the branch's latest run, on its tip, is green.

Stages are found by words in job names: build, unit, integration, dependency or SCA, static or SAST, secret, image scan,
DAST or dynamic, gate or release. Offline tests: `python -m pytest checkers/m8`.
Reference answer: `solution/m8` (planted, red) and `solution/m8-fixed` (green).

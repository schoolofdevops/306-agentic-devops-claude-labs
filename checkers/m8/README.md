# M8 checker: does your pipeline catch what it should, and refuse a weakened fix?

Run from the labs repository. It never compares your files with an answer.

```bash
python3 -m checkers.m8.check findings --file ~/northstar/findings.md          # Your turn first
python3 -m checkers.m8.check pipeline --repo <you>/northstar --planted-branch main --fixed-branch fix-findings
python3 -m checkers.m8.check relax --repo ~/northstar --base main --head fix-findings
python3 -m checkers.m8.check yourcall --repo <you>/northstar --branch <your branch>
```

- **pipeline** (reads GitHub with `gh`): on the planted branch each security stage is red and its failed log shows its
  own planted finding (a crash does not count), unit and integration tests pass, the release gate blocks; on the fix
  branch every stage passes; CODEOWNERS covers `.github/` and the rule files.
- **relax** (git only): the fix changes application code, touches nothing in `.github/`, `security/` or `.claude/`,
  adds no ignore entry and no inline suppression.
- **yourcall**: `security/zap-rules.tsv` makes 10021 FAIL, and the branch's latest run is green.

Stages are found by words in job names: unit, integration, dependency or SCA, static or SAST, secret, image scan,
DAST or dynamic, gate or release. Offline tests: `python -m pytest checkers/m8`.
Reference answer: `solution/m8` (planted, red) and `solution/m8-fixed` (green).

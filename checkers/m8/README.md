# M8 checker: does your pipeline catch what it should?

Run it after your pipeline has run on two branches of your Northstar repository: the one that still has the
four planted problems, and the one where you fixed them.

```bash
python -m checkers.m8.check --repo <you>/<your-northstar> --planted-branch main --fixed-branch fix-findings
```

It reads the results from GitHub (`gh` must be signed in) and passes when:

1. on the planted code, the dependency scan, static analysis, secret scan, image scan and DAST each fail, the unit
   and integration tests pass, and the release gate blocks;
2. on the fixed code, every stage passes;
3. CODEOWNERS covers the workflow and the security rule files, so an agent cannot weaken them unreviewed.

Stages are found by words in your job names: unit, integration, dependency or SCA, static or SAST, secret,
image scan, DAST or dynamic, gate or release. Name your jobs so each stage is clear.

It does not compare your files with any answer: your pipeline can look however you like.
Reference answer: branches `solution/m8` (planted, red) and `solution/m8-fixed` (green) of this repository.

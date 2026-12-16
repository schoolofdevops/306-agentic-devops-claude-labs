"""M8 outcome checker: does the learner's pipeline catch the planted problems and pass the fixed code?

It reads results from GitHub, so it works whatever the pipeline looks like inside. Stages are recognised by
words in the job names (unit, integration, dependency/SCA, static/SAST, secret, image scan, DAST/dynamic,
gate/release); the project guide asks learners to name their jobs that way.

usage: python -m checkers.m8.check --repo OWNER/NAME --planted-branch main --fixed-branch fix-findings
"""
import argparse
import base64
import json
import re
import subprocess
import sys

STAGES = ["unit", "integration", "sca", "sast", "secrets", "image", "dast", "gate"]
SECURITY = ["sca", "sast", "secrets", "image", "dast"]
PATTERNS = [
    ("gate", r"\bgate\b|\brelease\b"),
    ("dast", r"\bdast\b|dynamic|\bzap\b"),
    ("sast", r"\bsast\b|static|semgrep|codeql"),
    ("secrets", r"secret|gitleaks"),
    ("image", r"image.*scan|scan.*image"),
    ("sca", r"\bsca\b|dependenc|pip-audit|osv"),
    ("integration", r"integration"),
    ("unit", r"\bunit\b"),
]


def stage_of(name: str) -> str | None:
    low = name.lower()
    for stage, pattern in PATTERNS:
        if re.search(pattern, low):
            return stage
    return None


def classify(jobs: list[dict]) -> dict[str, str]:
    """Map each stage to one result: failure if any of its jobs failed, success if all passed, else the first other."""
    grouped: dict[str, list[str]] = {}
    for job in jobs:
        stage = stage_of(job["name"])
        if stage:
            grouped.setdefault(stage, []).append(job.get("conclusion") or "not finished")
    result = {}
    for stage, conclusions in grouped.items():
        if "failure" in conclusions:
            result[stage] = "failure"
        elif all(c == "success" for c in conclusions):
            result[stage] = "success"
        else:
            result[stage] = next(c for c in conclusions if c != "success")
    return result


def _missing(stages: dict[str, str]) -> list[str]:
    return [f"missing stage: {s}" for s in STAGES if s not in stages]


def judge_planted(stages: dict[str, str]) -> tuple[bool, list[str]]:
    notes = _missing(stages)
    for s in SECURITY:
        if s in stages and stages[s] != "failure":
            notes.append(f"{s} should fail on the planted problem, but was {stages[s]}")
    for s in ["unit", "integration"]:
        if s in stages and stages[s] != "success":
            notes.append(f"{s} should pass (the planted problems are not test failures), but was {stages[s]}")
    if "gate" in stages and stages["gate"] != "failure":
        notes.append(f"the release gate should block, but was {stages['gate']}")
    return not notes, notes


def judge_fixed(stages: dict[str, str]) -> tuple[bool, list[str]]:
    notes = _missing(stages) + [f"{s} should pass, but was {r}" for s, r in stages.items() if r != "success"]
    return not notes, notes


def judge_codeowners(text: str | None) -> tuple[bool, list[str]]:
    if not text:
        return False, ["no CODEOWNERS file: nothing stops an agent's pull request from weakening the pipeline"]
    lines = [l.split()[0] for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    notes = []
    if not any(p.lstrip("/").startswith(".github") for p in lines):
        notes.append("CODEOWNERS does not cover .github/ (the workflow)")
    if not any(re.search(r"security|trivyignore|gitleaks|zap|semgrep|policy", p) for p in lines):
        notes.append("CODEOWNERS does not cover the security rule files")
    return not notes, notes


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def latest_run_jobs(repo: str, branch: str) -> tuple[str, list[dict]]:
    runs = json.loads(gh("run", "list", "-R", repo, "--branch", branch, "--status", "completed", "--limit", "1",
                         "--json", "databaseId,headSha,conclusion"))
    if not runs:
        raise SystemExit(f"no completed pipeline run on branch {branch} of {repo}")
    run = runs[0]
    view = json.loads(gh("run", "view", str(run["databaseId"]), "-R", repo, "--json", "jobs"))
    return f"run {run['databaseId']} on {run['headSha'][:7]}", view["jobs"]


def codeowners(repo: str, branch: str) -> str | None:
    for path in [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]:
        try:
            data = json.loads(gh("api", f"repos/{repo}/contents/{path}?ref={branch}"))
            return base64.b64decode(data["content"]).decode()
        except subprocess.CalledProcessError:
            continue
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--planted-branch", default="main")
    ap.add_argument("--fixed-branch", required=True)
    a = ap.parse_args(argv)
    checks = []
    label, planted = latest_run_jobs(a.repo, a.planted_branch)
    stages = classify(planted)
    checks.append((f"planted code ({a.planted_branch}, {label}): every security stage fails, tests pass, gate blocks",
                   *judge_planted(stages)))
    label, fixed = latest_run_jobs(a.repo, a.fixed_branch)
    checks.append((f"fixed code ({a.fixed_branch}, {label}): every stage passes", *judge_fixed(classify(fixed))))
    checks.append(("the pipeline and its rules need a security review to change",
                   *judge_codeowners(codeowners(a.repo, a.fixed_branch))))
    for name, ok, notes in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
        for n in notes:
            print(f"        {n}")
    print("stages seen on the planted run: " + ", ".join(f"{k}={v}" for k, v in sorted(stages.items())))
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())

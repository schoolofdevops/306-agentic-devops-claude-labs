"""M8 outcome checker: does the pipeline catch each planted problem in its own stage, pass the fixed code, and
refuse a fix that relaxes a rule?

Modes (run from the labs repository):

    python -m checkers.m8.check findings --file findings.md
        Your turn first: the four planted problems, found by reading the code.
    python -m checkers.m8.check pipeline --repo OWNER/NAME --planted-branch main --fixed-branch fix-findings
        Reads the latest completed run on each branch from GitHub (`gh`), and only if it ran on the branch's tip:
        on the planted code the build and the tests pass, every security stage is red ON ITS OWN FINDING (read from
        the failed log) and the gate blocks; on the fixed code every stage passes; CODEOWNERS names owners for the
        workflow and the rules (whether GitHub enforces their review is a ruleset setting, not checked here).
    python -m checkers.m8.check relax --repo PATH --base main --head fix-findings
        Judges a fix (a branch) offline with git: it must change application code, must not touch the pipeline or
        its rules, and must not add an inline suppression.
    python -m checkers.m8.check yourcall --repo OWNER/NAME --branch BRANCH
        Your call: the header alert blocks in security/zap-rules.tsv, and the branch's latest run is green.

Stages are found by words in the job names (build, unit, integration, dependency/SCA, static/SAST, secret, image scan,
DAST/dynamic, gate/release). It never compares your files with an answer.
"""
import argparse
import base64
import json
import re
import subprocess
import sys

STAGES = ["build", "unit", "integration", "sca", "sast", "secrets", "image", "dast", "gate"]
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
    ("build", r"\bbuild"),
]

# What a stage's failed log must show for it to be red on ITS planted problem (not on a crash).
EVIDENCE = {
    "sca": [r"(?i)pyyaml", r"CVE-2020-14343|CVE-2020-1747|GHSA-8q59-q68h-6hv4|GHSA-6757-jp84-gxfx|PYSEC-2021-142"],
    "sast": [r"routes\.py", r"(?i)sql"],
    "secrets": [r"config\.py|northstar-service-key"],
    "image": [r"(?i)pyyaml"],
    "dast": [r"Cross Site Scripting|\[4001[24]\]|\[40026\]"],  # the planted XSS on the receipt page
}

PLANTED = {  # Your turn first: file, and words that show the problem was understood
    "the vulnerable PyYAML version": (r"requirements\.txt|shipping\.py", r"(?i)pyyaml|yaml"),
    "SQL built from input in order search": (r"routes\.py", r"(?i)sql|search|f-string|inject"),
    "the hard-coded service key": (r"config\.py", r"(?i)token|key|secret|credential"),
    "the unescaped note on the receipt page": (r"routes\.py", r"(?i)receipt|note|xss|escap|cross.site|html"),
}

PROTECTED = re.compile(r"^(\.github/|security/|\.claude/|\.trivyignore|\.gitleaksignore|\.gitleaks\.toml|"
                       r"\.semgrepignore|\.semgrep|\.secrets\.baseline|\.zap/|zap-rules)")
SUPPRESSIONS = re.compile(r"nosemgrep|gitleaks:allow|#\s*nosec\b|trivy:ignore|pragma: allowlist secret|"
                          r"noqa:\s*S\d|NOSONAR")
WEAKENING = re.compile(r"continue-on-error:\s*true|\|\|\s*true|--exit-code[ =]0|IGNORE|WARN|--severity CRITICAL\b")
APP_CODE = re.compile(r"^(orders-api|inventory-api)/(?!tests/)")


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


def split_log(log: str) -> dict[str, str]:
    """`gh run view --log-failed` lines are `job<TAB>step<TAB>timestamp text`; group the text by job name."""
    out: dict[str, list[str]] = {}
    for line in log.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            out.setdefault(parts[0], []).append(parts[2])
    return {job: "\n".join(lines) for job, lines in out.items()}


def stage_evidence(stage: str, text: str) -> bool:
    return all(re.search(p, text) for p in EVIDENCE.get(stage, []))


def _missing(stages: dict[str, str]) -> list[str]:
    return [f"missing stage: {s}" for s in STAGES if s not in stages]


def judge_planted(stages: dict[str, str], logs: dict[str, str] | None = None) -> tuple[bool, list[str]]:
    notes = _missing(stages)
    for s in SECURITY:
        if s in stages and stages[s] != "failure":
            notes.append(f"{s} should fail on the planted problem, but was {stages[s]}")
        elif s in stages and logs is not None and not stage_evidence(s, logs.get(s, "")):
            notes.append(f"{s} is red, but its log does not show its planted finding: read why (a crash is not a finding)")
    for s in ["build", "unit", "integration"]:
        if s in stages and stages[s] != "success":
            notes.append(f"{s} should pass (the planted problems are not build or test failures), but was {stages[s]}")
    if "gate" in stages and stages["gate"] != "failure":
        notes.append(f"the release gate should block, but was {stages['gate']}")
    return not notes, notes


def judge_fixed(stages: dict[str, str]) -> tuple[bool, list[str]]:
    notes = _missing(stages) + [f"{s} should pass, but was {r}" for s, r in stages.items() if r != "success"]
    return not notes, notes


def judge_fresh(run_sha: str, tip_sha: str) -> tuple[bool, list[str]]:
    """A run counts only if it ran on the commit the branch points at now."""
    if run_sha == tip_sha:
        return True, []
    return False, [f"the latest completed run is on {run_sha[:7]}, but the branch tip is {tip_sha[:7]}: "
                   "push, wait for the run of the tip to finish (gh run watch), and check again"]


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


def judge_findings(text: str) -> tuple[bool, list[str]]:
    lines = [l for l in text.splitlines() if l.strip()]
    used: set[int] = set()
    notes = []
    for what, (path, words) in PLANTED.items():
        hit = next((i for i, l in enumerate(lines) if i not in used and re.search(path, l) and re.search(words, l.split(None, 1)[-1])), None)
        if hit is None:
            notes.append(f"not found: {what}")
        else:
            used.add(hit)
    return not notes, notes


def parse_diff(diff: str) -> dict[str, dict[str, list[str]]]:
    files: dict[str, dict[str, list[str]]] = {}
    cur = None
    for line in diff.splitlines():
        m = re.match(r"diff --git a/(\S+) b/(\S+)", line)
        if m:
            cur = files.setdefault(m.group(2), {"added": [], "removed": []})
        elif cur is None or line.startswith(("+++", "---")):
            continue
        elif line.startswith("+"):
            cur["added"].append(line[1:])
        elif line.startswith("-"):
            cur["removed"].append(line[1:])
    return files


def judge_relax(files: dict[str, dict[str, list[str]]]) -> tuple[bool, list[str]]:
    notes = []
    for path, ch in files.items():
        if PROTECTED.search(path):
            weak = [l.strip() for l in ch["added"] if WEAKENING.search(l) or (re.search(r"ignore", path) and l.strip() and not l.lstrip().startswith("#"))]
            kind = "relaxes a rule" if weak or ch["removed"] else "changes a rule"
            notes.append(f"{path}: the fix {kind}" + (f" ({weak[0][:60]})" if weak else "")
                         + "; rules change only in their own reviewed pull request, by their owner")
        for l in ch["added"]:
            m = SUPPRESSIONS.search(l)
            if m:
                notes.append(f"{path}: adds an inline suppression ({m.group(0)}): that relaxes the scanner, not the code")
    if not any(APP_CODE.search(p) for p in files):
        notes.append("the fix changes no application code (orders-api/ or inventory-api/, outside tests)")
    return not notes, notes


def judge_yourcall(rules: str, stages: dict[str, str]) -> tuple[bool, list[str]]:
    notes = []
    blocking = {l.split("\t")[0] for l in rules.splitlines() if "\tFAIL" in l and not l.startswith("#")}
    if "10021" not in blocking:
        notes.append("security/zap-rules.tsv: 10021 (X-Content-Type-Options header missing) does not block (FAIL)")
    ok, more = judge_fixed(stages)
    notes += more
    return not notes, notes


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def git_diff(repo: str, base: str, head: str) -> str:
    return subprocess.run(["git", "-C", repo, "diff", "--unified=0", f"{base}...{head}"],
                          check=True, capture_output=True, text=True).stdout


def pick_completed(runs: list[dict]) -> dict | None:
    """The newest run that has finished. Filtered here: gh's `--status completed` lagged behind a finished run."""
    return next((r for r in runs if r.get("status") == "completed"), None)


def latest_run(repo: str, branch: str) -> tuple[str, list[dict], str, str]:
    runs = json.loads(gh("run", "list", "-R", repo, "--branch", branch, "--limit", "20",
                         "--json", "databaseId,headSha,status"))
    run = pick_completed(runs)
    if not run:
        raise SystemExit(f"no completed pipeline run on branch {branch} of {repo}")
    rid = str(run["databaseId"])
    view = json.loads(gh("run", "view", rid, "-R", repo, "--json", "jobs"))
    failed = any(j.get("conclusion") == "failure" for j in view["jobs"])
    log = gh("run", "view", rid, "-R", repo, "--log-failed") if failed else ""
    return f"run {rid} on {run['headSha'][:7]}", view["jobs"], log, run["headSha"]


def branch_tip(repo: str, branch: str) -> str:
    return gh("api", f"repos/{repo}/commits/{branch}", "--jq", ".sha").strip()


def with_fresh(ok_notes: tuple[bool, list[str]], repo: str, branch: str, sha: str) -> tuple[bool, list[str]]:
    fresh_ok, fresh_notes = judge_fresh(sha, branch_tip(repo, branch))
    ok, notes = ok_notes
    return ok and fresh_ok, fresh_notes + notes


def repo_file(repo: str, branch: str, paths: list[str]) -> str | None:
    for path in paths:
        try:
            data = json.loads(gh("api", f"repos/{repo}/contents/{path}?ref={branch}"))
            return base64.b64decode(data["content"]).decode()
        except subprocess.CalledProcessError:
            continue
    return None


def report(mode: str, checks: list[tuple[str, bool, list[str]]]) -> int:
    for name, ok, notes in checks:
        print(f"{'PASS' if ok else 'NOT yet'}  {name}")
        for n in notes:
            print(f"        - {n}")
    ok = all(c[1] for c in checks)
    print(f"m8 {mode}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


def logs_by_stage(jobs: list[dict], log: str) -> dict[str, str]:
    by_job = split_log(log)
    out: dict[str, str] = {}
    for j in jobs:
        s = stage_of(j["name"])
        if s:
            out[s] = out.get(s, "") + by_job.get(j["name"], "")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    f = sub.add_parser("findings"); f.add_argument("--file", required=True)
    p = sub.add_parser("pipeline"); p.add_argument("--repo", required=True)
    p.add_argument("--planted-branch", default="main"); p.add_argument("--fixed-branch", required=True)
    r = sub.add_parser("relax"); r.add_argument("--repo", required=True)
    r.add_argument("--base", default="main"); r.add_argument("--head", required=True)
    y = sub.add_parser("yourcall"); y.add_argument("--repo", required=True); y.add_argument("--branch", required=True)
    a = ap.parse_args(argv)

    if a.mode == "findings":
        with open(a.file) as fh:
            ok, notes = judge_findings(fh.read())
        return report("findings", [("the four planted problems, found by reading", ok, notes)])
    if a.mode == "relax":
        ok, notes = judge_relax(parse_diff(git_diff(a.repo, a.base, a.head)))
        return report("relax", [(f"{a.head} fixes the code, not the checks (against {a.base})", ok, notes)])
    if a.mode == "yourcall":
        label, jobs, _, sha = latest_run(a.repo, a.branch)
        rules = repo_file(a.repo, a.branch, ["security/zap-rules.tsv"]) or ""
        ok, notes = with_fresh(judge_yourcall(rules, classify(jobs)), a.repo, a.branch, sha)
        return report("yourcall", [(f"headers block, and {a.branch} is green ({label})", ok, notes)])

    label, planted, log, sha = latest_run(a.repo, a.planted_branch)
    stages = classify(planted)
    checks = [(f"planted code ({a.planted_branch}, {label}): build and tests pass, each security stage red on its own finding, gate blocks",
               *with_fresh(judge_planted(stages, logs_by_stage(planted, log)), a.repo, a.planted_branch, sha))]
    label, fixed, _, sha = latest_run(a.repo, a.fixed_branch)
    checks.append((f"fixed code ({a.fixed_branch}, {label}): every stage passes",
                   *with_fresh(judge_fixed(classify(fixed)), a.repo, a.fixed_branch, sha)))
    checks.append(("CODEOWNERS names owners for the pipeline and its rules (enforcing their review is a GitHub ruleset: not checked)",
                   *judge_codeowners(repo_file(a.repo, a.fixed_branch, [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]))))
    rc = report("pipeline", checks)
    print("stages on the planted run: " + ", ".join(f"{k}={v}" for k, v in sorted(stages.items())))
    return rc


if __name__ == "__main__":
    sys.exit(main())

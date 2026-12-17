#!/usr/bin/env python3
"""Print one line per pipeline stage for a GitHub Actions run: stage, job, result, and the first finding line.

    python3 stage_table.py <run-id> [--repo OWNER/NAME]
    python3 stage_table.py --latest [--branch main] [--repo OWNER/NAME]

Read-only: it calls `gh run list`, `gh run view --json jobs` and `gh run view --log-failed`.
"""
import argparse
import json
import re
import subprocess
import sys

STAGES = [  # (stage, words in the job name); first match wins
    ("release gate", r"\bgate\b|\brelease\b"),
    ("DAST", r"\bdast\b|dynamic|\bzap\b"),
    ("SAST", r"\bsast\b|static|semgrep"),
    ("secrets", r"secret|gitleaks"),
    ("image scan", r"image.*scan|scan.*image"),
    ("SCA", r"\bsca\b|dependenc"),
    ("integration", r"integration"),
    ("unit", r"\bunit\b"),
    ("build", r"\bbuild\b"),
]
# Lines in a failed log that name what was found, best first; the first that matches is shown per job.
FINDING = [r"FAIL-NEW: [1-9]", r"Total: \d+ \(", r"leaks found", r"❯❯❱ \S+|python\.[\w.-]+", r"Base64 High Entropy",
           r"\d+ failed", r"CVE-\d{4}-\d+"]
ANSI = re.compile(r"(\x1b|\^\[)\[[0-9;]*m")


def stage_of(name: str) -> str:
    low = name.lower()
    return next((s for s, p in STAGES if re.search(p, low)), "-")


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def first_findings(log: str) -> dict[str, str]:
    lines: dict[str, list[str]] = {}
    for line in log.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            text = ANSI.sub("", parts[2].split("Z ", 1)[-1]).strip()
            if not text.startswith("PASS"):
                lines.setdefault(parts[0], []).append(text)
    found: dict[str, str] = {}
    for job, texts in lines.items():
        for pattern in FINDING:
            hit = next((t for t in texts if re.search(pattern, t)), None)
            if hit:
                found[job] = hit.replace("\t", " ")[:110]
                break
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_id", nargs="?")
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--branch", default=None)
    ap.add_argument("--repo", default=None)
    a = ap.parse_args(argv)
    repo = ["-R", a.repo] if a.repo else []
    run_id = a.run_id
    if a.latest or not run_id:
        extra = ["--branch", a.branch] if a.branch else []
        runs = json.loads(gh("run", "list", *repo, *extra, "--limit", "1", "--json", "databaseId"))
        if not runs:
            print("no run found", file=sys.stderr)
            return 1
        run_id = str(runs[0]["databaseId"])
    view = json.loads(gh("run", "view", run_id, *repo, "--json", "jobs,headBranch,headSha,status,conclusion"))
    failed = any(j.get("conclusion") == "failure" for j in view["jobs"])
    findings = {}
    if failed and view["status"] == "completed":  # logs of failed jobs exist only once the run has finished
        try:
            findings = first_findings(gh("run", "view", run_id, *repo, "--log-failed"))
        except subprocess.CalledProcessError:
            pass
    print(f"run {run_id} on {view['headBranch']} ({view['headSha'][:7]}): {view['conclusion'] or view['status']}")
    for j in view["jobs"]:
        res = j.get("conclusion") or j.get("status")
        line = f"  {stage_of(j['name']):<13} {j['name']:<30} {res}"
        if j["name"] in findings:
            line += f"   {findings[j['name']]}"
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

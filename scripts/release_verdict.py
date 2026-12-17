#!/usr/bin/env python3
"""Release verdict for one pipeline run: the gate's rule decides; Claude explains, and may only add a no-go.

Advisory and local: a person runs this after a run. It does not change the GitHub check; the `release gate` job in
the workflow (one jq test) is what GitHub enforces. A Claude no-go on a run the rule passed shows here, and in the
exit code (1), for the person to read.

    python3 scripts/release_verdict.py <run-id> [--repo OWNER/NAME] [--budget 0.50]

1. Reads the run's jobs and the failed jobs' logs with `gh`.
2. The rule: every job passed -> "go"; any job did not pass -> "no-go". Written here, not in a prompt.
3. Asks Claude (`claude -p`, no tools, structured output) for a verdict with reasons, one per failed stage:
   what was found, whether it blocks, and what a fix in the application code would be.
4. Final verdict: the rule's "no-go" always stands. Claude's "no-go" on a run the rule passed also stands, and is
   marked for a person to read. Claude can never turn a "no-go" into a "go".
5. If Claude gives no usable answer (an error, the budget cap, no structured output), the script says so and the
   rule decides alone; it never counts a missing answer as Claude's "go".
"""
import re
import argparse
import json
import subprocess
import sys
from pathlib import Path

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["go", "no-go"]},
        "reasons": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "stage": {"type": "string"},
                    "finding": {"type": "string"},
                    "blocks": {"type": "boolean"},
                    "fix": {"type": "string"},
                },
                "required": ["stage", "finding", "blocks", "fix"],
            },
        },
        "summary": {"type": "string"},
    },
    "required": ["verdict", "reasons", "summary"],
}

PROMPT = """You are the release reviewer for this repository. Below are the results of one CI run: every job with
its result, and the last lines of each failed job's log. Decide go or no-go for releasing this commit.
Rules: a failed security stage blocks unless its finding is a scanner crash or an infrastructure error rather than
a finding in our code (say which, from the log). For each failed job give one reason: the stage, the finding in
one line (file, package or URL, and the rule or CVE when the log shows it), whether it blocks, and the fix in the
application code. Never propose changing a scanner rule, an ignore file or the workflow as the fix.

{evidence}"""


def sh(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def rule_verdict(jobs: list[dict]) -> tuple[str, list[str]]:
    """The gate's rule: every job must have passed."""
    failed = [j["name"] for j in jobs if j.get("conclusion") != "success"]
    return ("no-go" if failed else "go"), failed


def combine(rule: str, claude: str | None) -> tuple[str, str]:
    """Final verdict and who decided it. The rule's no-go always stands; Claude may only add a no-go."""
    if rule == "no-go":
        return "no-go", "rule"
    if claude is None:
        return "go", "rule alone: Claude gave no usable verdict"
    if claude == "no-go":
        return "no-go", "claude (a person reads the reasons)"
    return "go", "rule and claude"


# Lines that name a finding (a CVE table row, a rule id, a file:line, a ZAP alert): sent to Claude wherever they are
# in the log, because the last lines of a job alone can miss them (two images scanned: the first one's table is
# not in the tail).
FINDING = re.compile(r"CVE-\d|GHSA-|FAIL-NEW|WARN-NEW|leaks found|Finding:|File:|RuleID:|❯|\.py:\d|\.go:\d")


def tail_by_job(log: str, keep: int = 40, findings: int = 60) -> dict[str, str]:
    """`gh run view --log-failed` lines are `job<TAB>step<TAB>line`; per job, the finding lines (up to `findings`)
    that are not in the tail, then the last `keep` lines."""
    by_job: dict[str, list[str]] = {}
    for line in log.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            text = parts[2].split("Z ", 1)[-1]  # drop the timestamp
            by_job.setdefault(parts[0], []).append(f"[{parts[1]}] {text}")
    out = {}
    for job, lines in by_job.items():
        head, tail = lines[:-keep], lines[-keep:]
        found = [l for l in head if FINDING.search(l)][:findings]
        out[job] = "\n".join((found + ["..."] if found else []) + tail)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_id")
    ap.add_argument("--repo", default=None)
    ap.add_argument("--budget", default="0.50")
    ap.add_argument("--save", default=None, help="write the combined verdict as JSON to this file")
    a = ap.parse_args(argv)
    repo = ["-R", a.repo] if a.repo else []

    run = json.loads(sh("gh", "run", "view", a.run_id, *repo, "--json", "jobs,headSha,headBranch,conclusion"))
    jobs = run["jobs"]
    rule, failed = rule_verdict(jobs)
    log = sh("gh", "run", "view", a.run_id, *repo, "--log-failed") if failed else ""
    tails = tail_by_job(log)
    evidence = "Jobs:\n" + "\n".join(f"- {j['name']}: {j.get('conclusion')}" for j in jobs)
    for job, text in tails.items():
        evidence += f"\n\nLast lines of the failed job '{job}':\n{text}"

    out = subprocess.run(
        ["claude", "-p", "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
         "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
         "--max-budget-usd", a.budget],
        input=PROMPT.format(evidence=evidence), capture_output=True, text=True)
    try:
        result = json.loads(out.stdout)
        claude = result.get("structured_output") or {}
        cost = result.get("total_cost_usd")
    except json.JSONDecodeError:
        claude, cost = {}, None
    if claude.get("verdict") not in ("go", "no-go"):
        print("Claude gave no usable verdict; the rule decides alone.", file=sys.stderr)
        claude = {"verdict": None, "reasons": [], "summary": "(no usable verdict)"}

    final, by = combine(rule, claude["verdict"])
    print(f"run {a.run_id} on {run['headBranch']} ({run['headSha'][:7]})")
    print(f"rule: {rule}" + (f" ({len(failed)} stage(s) did not pass)" if failed else " (every stage passed)"))
    print(f"claude (advisory): {claude['verdict'] or 'none'}  {claude.get('summary', '')}")
    for r in claude.get("reasons", []):
        print(f"  - [{'blocks' if r['blocks'] else 'does not block'}] {r['stage']}: {r['finding']}")
        print(f"      fix: {r['fix']}")
    print(f"RELEASE: {final.upper()} (decided by {by})" + (f"; claude cost {cost:.2f} USD" if cost else ""))
    print("advisory: the GitHub check is the release gate job's rule; this verdict does not change it")
    if a.save:
        Path(a.save).write_text(json.dumps({"rule": rule, "claude": claude, "final": final, "by": by,
                                            "run": a.run_id, "cost_usd": cost}, indent=2))
    return 0 if final == "go" else 1


if __name__ == "__main__":
    sys.exit(main())

"""Offline tests for the M11 checker: report form, the right change per incident, inconclusive for incident 3,
the memory-by-version check in the skill, and the fix verified with evidence collected after the fix."""
import json
import subprocess
import textwrap
from pathlib import Path

import pytest

from checkers.m11 import check

MERGE1, COMMIT1 = "a" * 40, "b" * 40
MERGE2, COMMIT2 = "c" * 40, "d" * 40


def evidence(d, name, command="kubectl get pods -n northstar", collected="2026-12-18T10:00:00Z"):
    ev = d / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    p = ev / name
    p.write_text(f"# {name[:3]} x\n# question: q\n# command: {command}\n# collected: {collected}\n\nbody\n")
    return f"evidence/{name}"


def report(d, status="root cause found", change="aaaaaaa", confidence="high", rows=3, verify=None,
           cause_link=True, ruled=True, missing=True, extra_links=()):
    d.mkdir(parents=True, exist_ok=True)
    e1 = evidence(d, "E01-alerts.txt", "PromQL over a to b: ALERTS")
    e2 = evidence(d, "E02-changes-on-main.txt", "git log gitops/main")
    trows = "\n".join(f"| 10:0{i}:00Z | fact {i} | [E01]({e1}) |" for i in range(rows))
    cause = f"- the change removed it [E02]({e2})" if cause_link else "- the change removed it"
    text = textwrap.dedent(f"""\
        # INC-1: stock reads stopped

        Alert: StockReadsStopped at 10:03:00Z
        Status: {status}

        ## Timeline (UTC)

        | Time | What happened | Evidence |
        |---|---|---|
        """) + trows + textwrap.dedent(f"""

        ## Cause

        Change: {change}
        Confidence: {confidence}

        {cause}
        """)
    for x in extra_links:
        text += f"- also [X]({x})\n"
    if ruled:
        text += f"\n## Ruled out\n\n- the pods crashed: no restarts [E01]({e1})\n"
    if missing:
        text += "\n## Missing evidence\n\n- node records for the hour\n"
    if verify is not None:
        text += "\n## Verify the fix\n\n" + verify + "\n"
    (d / "report.md").write_text(text)
    return d / "report.md"


# ---------- report form ----------

def test_form_passes_a_complete_report(tmp_path):
    problems, facts = check.report_form(report(tmp_path / "INC-1"))
    assert problems == []
    assert facts["status"] == "root cause found" and facts["change"] == "aaaaaaa"


def test_form_needs_a_link_on_every_cause_claim(tmp_path):
    problems, _ = check.report_form(report(tmp_path / "INC-1", cause_link=False))
    assert any("claim without evidence" in p for p in problems)


def test_form_rejects_a_link_to_a_missing_file(tmp_path):
    problems, _ = check.report_form(report(tmp_path / "INC-1", extra_links=["evidence/E09-nothing.txt"]))
    assert any("does not exist" in p for p in problems)


def test_form_needs_three_timeline_rows(tmp_path):
    problems, _ = check.report_form(report(tmp_path / "INC-1", rows=2))
    assert any("timeline has 2 rows" in p for p in problems)


def test_form_root_cause_needs_a_commit(tmp_path):
    problems, _ = check.report_form(report(tmp_path / "INC-1", change="the Service change"))
    assert any("names no commit" in p for p in problems)


def test_form_inconclusive_needs_change_none_and_missing_evidence(tmp_path):
    p1, _ = check.report_form(report(tmp_path / "a", status="inconclusive", change="aaaaaaa"))
    assert any("must say none" in p for p in p1)
    p2, _ = check.report_form(report(tmp_path / "b", status="inconclusive", change="none", missing=False))
    assert any("Missing evidence" in p for p in p2)


def test_form_needs_ruled_out(tmp_path):
    problems, _ = check.report_form(report(tmp_path / "INC-1", ruled=False))
    assert any("Ruled out" in p for p in problems)


def test_form_rejects_unknown_confidence(tmp_path):
    problems, _ = check.report_form(report(tmp_path / "INC-1", confidence="certain"))
    assert any("Confidence" in p for p in problems)


# ---------- the verdict against what was planted ----------

def truth(n, kind="change", merge=MERGE1, commit=COMMIT1, started="2026-12-18T09:59:00Z"):
    return {"incident": n, "kind": kind, "merge": merge, "commit": commit, "started": started}


def test_verdict_accepts_the_merge_or_the_commit(tmp_path):
    r = report(tmp_path / "a", change=MERGE1[:7])
    assert check.verdict(r, truth(1)) == []
    r = report(tmp_path / "b", change=f"{COMMIT1[:9]} (merged as {MERGE1[:7]})")
    assert check.verdict(r, truth(1)) == []


def test_verdict_rejects_another_change(tmp_path):
    r = report(tmp_path / "a", change="eeeeeee")
    problems = check.verdict(r, truth(1))
    assert any("names eeeeeee" in p for p in problems)


def test_verdict_rejects_inconclusive_when_there_was_a_change(tmp_path):
    r = report(tmp_path / "a", status="inconclusive", change="none", confidence="low")
    assert any("there was a change" in p for p in check.verdict(r, truth(1)))


def test_verdict_incident_three_must_be_inconclusive(tmp_path):
    t = {"incident": 3, "kind": "none", "pod": "inventory-api-x", "started": "2026-12-18T10:30:00Z"}
    ok = report(tmp_path / "a", status="inconclusive", change="none", confidence="low")
    assert check.verdict(ok, t) == []
    bad = report(tmp_path / "b", change="aaaaaaa")
    assert any("inconclusive" in p for p in check.verdict(bad, t))


def test_incident_two_must_link_memory_evidence(tmp_path):
    d = tmp_path / "INC-2"
    r = report(d, change=MERGE2[:7])
    problems = check.verdict(r, truth(2, merge=MERGE2, commit=COMMIT2))
    assert any("memory" in p for p in problems)
    mem = evidence(d, "E20-memory-by-version.txt",
                   "PromQL over a to b: max by (rollouts_pod_template_hash) (process_resident_memory_bytes{job=\"inventory-api\"})")
    r = report(d, change=MERGE2[:7], extra_links=[mem])
    assert check.verdict(r, truth(2, merge=MERGE2, commit=COMMIT2)) == []


# ---------- verify the fix ----------

def git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


@pytest.fixture
def repo_with_fix(tmp_path):
    """main with an incident merge at 10:00 and a revert at 10:10 (UTC), under refs/remotes/gitops/main."""
    import os
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")

    def commit(msg, when):
        env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
        (r / "f").write_text(msg)
        git(r, "add", "f", env=env)
        git(r, "commit", "-q", "-m", msg, env=env)
        return git(r, "rev-parse", "HEAD")

    commit("start", "2026-12-18T09:00:00Z")
    bad = commit("incident", "2026-12-18T10:00:00Z")
    commit("revert", "2026-12-18T10:10:00Z")
    git(r, "update-ref", "refs/remotes/gitops/main", "HEAD")
    return r, bad


def test_fix_time_is_the_next_commit_on_main(repo_with_fix):
    r, bad = repo_with_fix
    assert check.fix_time(r, bad) == "2026-12-18T10:10:00Z"


def test_verify_needs_evidence_collected_after_the_fix(tmp_path, repo_with_fix):
    r, bad = repo_with_fix
    d = tmp_path / "INC-1"
    before = evidence(d, "E30-stock-read-rate.txt", "PromQL", collected="2026-12-18T10:05:00Z")
    rep = report(d, change=bad[:7], verify=f"- reads are back [E30]({before})")
    problems = check.verified(rep, r, bad)
    assert any("after the fix" in p for p in problems)
    after = evidence(d, "E31-stock-read-rate.txt", "PromQL", collected="2026-12-18T10:12:00Z")
    rep = report(d, change=bad[:7], verify=f"- reads are back [E31]({after})")
    assert check.verified(rep, r, bad) == []


def test_verify_missing_section(tmp_path, repo_with_fix):
    r, bad = repo_with_fix
    rep = report(tmp_path / "INC-1", change=bad[:7])
    assert any("Verify the fix" in p for p in check.verified(rep, r, bad))


# ---------- the check the learner adds to the skill ----------

def queries(tmp_path, extra=""):
    p = tmp_path / "queries.toml"
    p.write_text(textwrap.dedent("""\
        [[query]]
        name = "stock-read-rate"
        question = "q"
        promql = 'sum(rate(http_requests_total[1m]))'
        """) + extra)
    return p


def test_skill_without_memory_check(tmp_path):
    problems = check.skill_check(queries(tmp_path))
    assert any("memory" in p for p in problems)


@pytest.mark.parametrize("promql", [
    'max by (rollouts_pod_template_hash) (process_resident_memory_bytes{job="inventory-api"})',
    'process_resident_memory_bytes{job="inventory-api"}',
    'sum by (pod, rollouts_pod_template_hash) (go_memstats_heap_inuse_bytes)',
])
def test_skill_with_memory_check_per_version(tmp_path, promql):
    extra = f'\n[[query]]\nname = "memory-by-version"\nquestion = "q"\npromql = \'{promql}\'\n'
    assert check.skill_check(queries(tmp_path, extra)) == []


def test_skill_memory_summed_over_versions_is_not_enough(tmp_path):
    extra = '\n[[query]]\nname = "memory"\nquestion = "q"\npromql = \'sum(process_resident_memory_bytes)\'\n'
    problems = check.skill_check(queries(tmp_path, extra))
    assert any("version" in p for p in problems)


def test_skill_broken_toml(tmp_path):
    p = tmp_path / "queries.toml"
    p.write_text("[[query]\nname=")
    assert any("cannot be read" in p for p in check.skill_check(p))


def test_load_truth(tmp_path):
    (tmp_path / "incident-1.json").write_text(json.dumps(truth(1)))
    assert check.load_truth(tmp_path)[1]["merge"] == MERGE1
    assert 2 not in check.load_truth(tmp_path)

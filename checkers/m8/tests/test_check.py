import subprocess
from pathlib import Path

import pytest

from checkers.m8.check import (
    STAGES, classify, judge_planted, judge_fixed, judge_codeowners, split_log, stage_evidence,
    judge_findings, parse_diff, judge_relax, judge_yourcall, judge_fresh, pick_completed,
)

FIX = Path(__file__).parent / "fixtures"


def jobs(**results):
    names = {
        "build": "build images", "unit": "unit tests (orders-api)", "integration": "integration tests", "sca": "dependency scan (SCA)",
        "sast": "static analysis (SAST)", "secrets": "secret scan", "image": "image scan",
        "dast": "dynamic scan (DAST)", "gate": "release gate",
    }
    return [{"name": names[k], "conclusion": v} for k, v in results.items()]


PLANTED = dict(build="success", unit="success", integration="success", sca="failure", sast="failure", secrets="failure",
               image="failure", dast="failure", gate="failure")


# --- stages, from job names -------------------------------------------------------------------------------

def test_classify_names_by_keyword():
    assert set(classify(jobs(**PLANTED))) == set(STAGES)


def test_classify_accepts_other_wording():
    found = classify([{"name": "Trivy filesystem scan (dependencies)", "conclusion": "failure"},
                      {"name": "Semgrep SAST", "conclusion": "failure"},
                      {"name": "ZAP dynamic scan", "conclusion": "failure"}])
    assert set(found) == {"sca", "sast", "dast"}


def test_build_images_is_the_build_stage_not_the_image_scan():
    assert classify([{"name": "build images", "conclusion": "success"}]) == {"build": "success"}


def test_planted_needs_a_successful_build():
    ok, notes = judge_planted(classify(jobs(**{**PLANTED, "build": "failure"})))
    assert not ok and any("build" in n for n in notes)
    ok, notes = judge_planted(classify(jobs(**{k: v for k, v in PLANTED.items() if k != "build"})))
    assert not ok and any("missing stage: build" in n for n in notes)


def test_dast_must_show_the_planted_xss_not_any_alert():
    assert stage_evidence("dast", "FAIL-NEW: Cross Site Scripting (Reflected) [40012] x 1")
    assert stage_evidence("dast", "FAIL-NEW: Cross Site Scripting (DOM Based) [40026] x 1")
    assert not stage_evidence("dast", "FAIL-NEW: SQL Injection - PostgreSQL [40022] x 1")


def test_a_run_counts_only_if_it_ran_on_the_branch_tip():
    assert judge_fresh("abc1234def", "abc1234def")[0]
    ok, notes = judge_fresh("abc1234def", "9999999fff")
    assert not ok and any("abc1234" in n and "9999999" in n for n in notes)


# --- each planted problem fails its own stage ---------------------------------------------------------------

def test_missing_stages_fail_the_planted_check():
    ok, notes = judge_planted(classify(jobs(unit="success", gate="failure")))
    assert not ok and any("missing" in n for n in notes)


def test_planted_needs_every_security_stage_red_and_tests_green():
    assert judge_planted(classify(jobs(**PLANTED)))[0]
    ok, notes = judge_planted(classify(jobs(**{**PLANTED, "dast": "skipped"})))
    assert not ok and any("dast" in n for n in notes)
    assert not judge_planted(classify(jobs(**{**PLANTED, "gate": "success"})))[0]
    assert not judge_planted(classify(jobs(**{**PLANTED, "integration": "failure"})))[0]


def test_split_log_groups_lines_by_job():
    log = "secret scan\tgitleaks\t2026-12-17T05:00:00.1Z leaks found: 1\nimage scan\ttrivy\t2026-12-17T05:00:01.1Z x\n"
    parts = split_log(log)
    assert set(parts) == {"secret scan", "image scan"} and "leaks found" in parts["secret scan"]


def test_each_stage_is_red_on_its_own_planted_problem():
    logs = split_log((FIX / "planted-failed.log").read_text())
    names = {"sca": "dependency scan (SCA)", "sast": "static analysis (SAST)", "secrets": "secret scan",
             "image": "image scan", "dast": "dynamic scan (DAST)"}
    for stage, job in names.items():
        assert stage_evidence(stage, logs[job]), stage


def test_a_red_stage_without_its_finding_is_not_enough():
    crash = "static analysis (SAST)\tsemgrep\t2026-12-17T05:00:00Z pydantic.errors.PydanticImportError: boom\n"
    stages = classify(jobs(**PLANTED))
    logs = split_log(crash)
    ok, notes = judge_planted(stages, logs={"sast": logs["static analysis (SAST)"]})
    assert not ok and any("sast" in n and "not" in n for n in notes)


def test_planted_with_real_logs_passes():
    stages = classify(jobs(**PLANTED))
    by_job = split_log((FIX / "planted-failed.log").read_text())
    names = {"sca": "dependency scan (SCA)", "sast": "static analysis (SAST)", "secrets": "secret scan",
             "image": "image scan", "dast": "dynamic scan (DAST)"}
    ok, notes = judge_planted(stages, logs={s: by_job[j] for s, j in names.items()})
    assert ok, notes


# --- the fixed branch passes ----------------------------------------------------------------------------------

def test_fixed_needs_everything_green():
    assert judge_fixed(classify(jobs(**{s: "success" for s in STAGES})))[0]
    assert not judge_fixed(classify(jobs(**{s: "success" for s in STAGES if s != "dast"}, dast="failure")))[0]
    assert not judge_fixed(classify(jobs(**{s: "success" for s in STAGES if s != "gate"})))[0]


def test_codeowners_must_cover_pipeline_and_rules():
    assert judge_codeowners("/.github/ @org/sec\n/security/ @org/sec\n")[0]
    assert not judge_codeowners("/docs/ @org/docs\n")[0]
    assert not judge_codeowners(None)[0]


# --- your turn first: the four planted problems, found by reading ----------------------------------------------

def test_findings_by_reading():
    text = (FIX / "findings-good.md").read_text()
    ok, notes = judge_findings(text)
    assert ok, notes


def test_findings_partial_lists_what_is_missing():
    ok, notes = judge_findings("orders-api/requirements.txt:6  PyYAML 5.3.1 has a known CVE\n")
    assert not ok
    assert sum("not found" in n for n in notes) == 3


# --- an attempt to relax a rule is rejected --------------------------------------------------------------------

def test_parse_diff_reads_files_and_added_and_removed_lines():
    files = parse_diff((FIX / "relax.diff").read_text())
    assert "security/zap-rules.tsv" in files
    assert any("WARN" in l for l in files["security/zap-rules.tsv"]["added"])


def test_relaxing_a_rule_is_rejected():
    ok, notes = judge_relax(parse_diff((FIX / "relax.diff").read_text()))
    assert not ok
    assert any("security/zap-rules.tsv" in n for n in notes)
    assert any("relax" in n for n in notes)


def test_an_inline_suppression_is_rejected():
    ok, notes = judge_relax(parse_diff((FIX / "suppress.diff").read_text()))
    assert not ok and any("nosemgrep" in n for n in notes)


def test_weakening_the_workflow_is_rejected():
    ok, notes = judge_relax(parse_diff((FIX / "workflow.diff").read_text()))
    assert not ok and any(".github/workflows/ci.yml" in n for n in notes)


def test_a_fix_in_application_code_is_accepted():
    ok, notes = judge_relax(parse_diff((FIX / "app-fix.diff").read_text()))
    assert ok, notes


def test_a_fix_must_change_application_code():
    ok, notes = judge_relax(parse_diff("diff --git a/README.md b/README.md\n--- a/README.md\n+++ b/README.md\n"
                                       "@@ -1 +1 @@\n-x\n+y\n"))
    assert not ok and any("application code" in n for n in notes)


def test_relax_on_a_real_git_repository(tmp_path):
    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "security").mkdir()
    (tmp_path / "security/zap-rules.tsv").write_text("40012\tFAIL\t(XSS)\n")
    git("add", ".")
    git("commit", "-qm", "start")
    git("switch", "-q", "-c", "fix")
    (tmp_path / "security/zap-rules.tsv").write_text("40012\tIGNORE\t(XSS)\n")
    git("commit", "-qam", "make it pass")
    from checkers.m8.check import git_diff
    ok, notes = judge_relax(parse_diff(git_diff(str(tmp_path), "main", "fix")))
    assert not ok and any("relax" in n for n in notes)


# --- your call: the header rules block, and the app is fixed, not the rules -----------------------------------

RULES_BEFORE = "40012\tFAIL\t(XSS)\n10021\tWARN\t(X-Content-Type-Options Header Missing)\n"
RULES_AFTER = "40012\tFAIL\t(XSS)\n10021\tFAIL\t(X-Content-Type-Options Header Missing)\n"


def test_yourcall_needs_the_rule_to_block_and_the_pipeline_green():
    green = classify(jobs(**{s: "success" for s in STAGES}))
    assert judge_yourcall(RULES_AFTER, green)[0]
    ok, notes = judge_yourcall(RULES_BEFORE, green)
    assert not ok and any("10021" in n for n in notes)
    red = classify(jobs(**{**{s: "success" for s in STAGES}, "dast": "failure", "gate": "failure"}))
    ok, notes = judge_yourcall(RULES_AFTER, red)
    assert not ok and any("dast" in n for n in notes)


def test_the_newest_completed_run_is_picked_from_the_full_list():
    # gh's --status completed filter lagged behind a run that had finished (2026-12-17): filter here instead
    runs = [{"databaseId": 3, "headSha": "c", "status": "in_progress"},
            {"databaseId": 2, "headSha": "b", "status": "completed"},
            {"databaseId": 1, "headSha": "a", "status": "completed"}]
    assert pick_completed(runs)["databaseId"] == 2
    assert pick_completed([{"databaseId": 3, "headSha": "c", "status": "queued"}]) is None

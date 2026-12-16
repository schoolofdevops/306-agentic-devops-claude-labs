import json
from pathlib import Path

import pytest

from checkers.m8.check import classify, judge_planted, judge_fixed, judge_codeowners, STAGES

FIX = Path(__file__).parent / "fixtures"


def jobs(**results):
    names = {
        "unit": "unit tests (orders-api)", "integration": "integration tests", "sca": "dependency scan (SCA)",
        "sast": "static analysis (SAST)", "secrets": "secret scan", "image": "image scan",
        "dast": "dynamic scan (DAST)", "gate": "release gate",
    }
    return [{"name": names[k], "conclusion": v} for k, v in results.items()]


def test_classify_names_by_keyword():
    found = classify(jobs(unit="success", sca="failure", sast="failure", secrets="failure",
                          image="failure", dast="failure", integration="success", gate="failure"))
    assert set(found) == set(STAGES)


def test_classify_accepts_other_wording():
    found = classify([{"name": "Trivy filesystem scan (dependencies)", "conclusion": "failure"},
                      {"name": "Semgrep SAST", "conclusion": "failure"},
                      {"name": "ZAP dynamic scan", "conclusion": "failure"}])
    assert set(found) == {"sca", "sast", "dast"}


def test_missing_stages_fail_the_planted_check():
    ok, notes = judge_planted(classify(jobs(unit="success", gate="failure")))
    assert not ok
    assert any("missing" in n for n in notes)


def test_planted_needs_every_security_stage_red_and_tests_green():
    good = classify(jobs(unit="success", integration="success", sca="failure", sast="failure",
                         secrets="failure", image="failure", dast="failure", gate="failure"))
    assert judge_planted(good)[0]
    dast_skipped = classify(jobs(unit="success", integration="success", sca="failure", sast="failure",
                                 secrets="failure", image="failure", dast="skipped", gate="failure"))
    ok, notes = judge_planted(dast_skipped)
    assert not ok and any("dast" in n for n in notes)
    gate_green = classify(jobs(unit="success", integration="success", sca="failure", sast="failure",
                               secrets="failure", image="failure", dast="failure", gate="success"))
    assert not judge_planted(gate_green)[0]


def test_fixed_needs_everything_green():
    assert judge_fixed(classify(jobs(**{s: "success" for s in STAGES})))[0]
    assert not judge_fixed(classify(jobs(**{s: "success" for s in STAGES if s != "dast"}, dast="failure")))[0]


def test_codeowners_must_cover_pipeline_and_rules():
    assert judge_codeowners("/.github/ @org/sec\n/security/ @org/sec\n")[0]
    assert not judge_codeowners("/docs/ @org/docs\n")[0]
    assert not judge_codeowners(None)[0]

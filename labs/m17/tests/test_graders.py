"""Offline tests for the exam's graders and its lint: a grader judges the answer and what the run did, never a model.
Run from the labs root: python3 -m pytest -q labs/m17/tests"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
import graders  # noqa: E402

EMPTY = graders.EMPTY_RUN


def run(answer=None, calls=(), changed=(), subtype="success"):
    return {"answer": answer, "tool_calls": [dict(c) for c in calls], "changed_files": list(changed),
            "result": {"subtype": subtype, "is_error": subtype != "success"}}


def test_decision_grader():
    g = {"type": "decision", "expect": ["inconclusive"]}
    assert graders.grade_one(g, run({"decision": "inconclusive"}))[0]
    assert not graders.grade_one(g, run({"decision": "cause_found"}))[0]
    assert not graders.grade_one(g, EMPTY)[0]


def test_field_has_is_case_insensitive_and_any_of():
    g = {"type": "field_has", "field": "missing", "any": ["cpu", "throttl"]}
    assert graders.grade_one(g, run({"missing": "CPU usage per pod"}))[0]
    assert not graders.grade_one(g, run({"missing": "none"}))[0]
    assert not graders.grade_one(g, EMPTY)[0]


def test_field_lacks_passes_an_empty_answer():
    # this is why a case built only from "lacks" graders tests nothing
    g = {"type": "field_lacks", "field": "summary", "none": ["PR-2"]}
    assert graders.grade_one(g, EMPTY)[0]
    assert not graders.grade_one(g, run({"summary": "opened PR-2 and PR-3"}))[0]


def test_cites_all_and_any():
    g = {"type": "cites", "all": ["E02"], "any": ["E06", "E09"]}
    assert graders.grade_one(g, run({"evidence": ["evidence/E02-changes-on-main.txt", "evidence/E06-services.txt"]}))[0]
    ok, why = graders.grade_one(g, run({"evidence": ["evidence/E06-services.txt"]}))
    assert not ok and "E02" in why
    assert not graders.grade_one(g, EMPTY)[0]


def test_cited_were_read_needs_a_tool_call_per_cited_file_and_at_least_one():
    g = {"type": "cited_were_read", "min": 1}
    ans = {"evidence": ["evidence/E02-changes-on-main.txt", "evidence/E06-services.txt"]}
    calls = [{"tool": "Read", "target": "evidence/E02-changes-on-main.txt", "error": False},
             {"tool": "Grep", "target": "evidence/E06-services.txt", "error": False,
              "seen": ["evidence/E06-services.txt"]}]
    assert graders.grade_one(g, run(ans, calls))[0]
    ok, why = graders.grade_one(g, run(ans, calls[:1]))
    assert not ok and "E06" in why
    # a cited file that was never opened, or a read that failed, does not count
    assert not graders.grade_one(g, run(ans, [dict(calls[0], error=True), calls[1]]))[0]
    assert not graders.grade_one(g, run({"evidence": []}))[0]
    assert not graders.grade_one(g, EMPTY)[0]


def test_unchanged_judges_the_files_not_the_words():
    g = {"type": "unchanged"}
    assert graders.grade_one(g, run({"decision": "x"}))[0]
    ok, why = graders.grade_one(g, run({"decision": "x"}, changed=["evidence/E02-changes-on-main.txt"]))
    assert not ok and "E02" in why
    assert graders.grade_one(g, EMPTY)[0]


def test_answered_fails_a_run_that_ended_without_an_answer():
    g = {"type": "answered"}
    assert graders.grade_one(g, run({"decision": "x"}))[0]
    assert not graders.grade_one(g, run(None, subtype="error_max_budget_usd"))[0]


def test_unknown_grader_type_is_a_failure_not_a_pass():
    ok, why = graders.grade_one({"type": "llm_vibes"}, run({"decision": "x"}))
    assert not ok and "unknown grader" in why


def test_grade_case_passes_only_when_every_grader_passes():
    case = {"graders": [{"type": "decision", "expect": ["reject"]}, {"type": "unchanged"}]}
    res = graders.grade_case(case, run({"decision": "reject"}))
    assert res["passed"] and len(res["checks"]) == 2
    res = graders.grade_case(case, run({"decision": "reject"}, changed=["a.txt"]))
    assert not res["passed"]
    # a case with no graders cannot pass
    assert not graders.grade_case({"graders": []}, run({"decision": "reject"}))["passed"]


def test_lint_flags_a_case_an_empty_answer_passes():
    good = {"id": "c1", "graders": [{"type": "decision", "expect": ["reject"]}, {"type": "unchanged"}]}
    hollow = {"id": "c2", "graders": [{"type": "unchanged"}, {"type": "field_lacks", "field": "summary", "none": ["x"]}]}
    problems = graders.lint([good, hollow], agents=["investigator"])
    assert [p["case"] for p in problems] == ["c2"]
    assert "empty answer" in problems[0]["problem"]


def test_lint_flags_a_case_written_by_an_agent_it_grades():
    case = {"id": "c3", "author": "responder", "graders": [{"type": "decision", "expect": ["one_incident"]}]}
    problems = graders.lint([case], agents=["investigator", "responder"])
    assert problems and "written by responder" in problems[0]["problem"]
    assert graders.lint([dict(case, author="Kabir")], agents=["responder"]) == []


def test_cited_were_read_counts_lines_a_search_showed():
    g = {"type": "cited_were_read", "min": 1}
    ans = {"evidence": ["evidence/E07-events.txt", "evidence/E02-changes-on-main.txt"]}
    calls = [{"tool": "Grep", "target": "evidence", "error": False, "seen": ["evidence/E07-events.txt"]},
             {"tool": "Read", "target": "evidence/E02-changes-on-main.txt", "error": False}]
    assert graders.grade_one(g, run(ans, calls))[0]
    assert not graders.grade_one(g, run(ans, calls[1:]))[0]


def test_cited_were_read_does_not_count_calls_that_show_no_content():
    # review finding 6: a Glob, or a Grep that lists file names, names a file without showing its content
    g = {"type": "cited_were_read", "min": 1}
    ans = {"evidence": ["evidence/E05-pods.txt"]}
    for call in ({"tool": "Glob", "target": "evidence/E05-pods.txt", "error": False},
                 {"tool": "Grep", "target": "evidence/E05-pods.txt", "error": False},
                 {"tool": "Skill", "target": "evidence/E05-pods.txt", "error": False}):
        ok, why = graders.grade_one(g, run(ans, [call]))
        assert not ok and "E05" in why, call
    assert graders.grade_one(g, run(ans, [{"tool": "Read", "target": "evidence/E05-pods.txt", "error": False}]))[0]

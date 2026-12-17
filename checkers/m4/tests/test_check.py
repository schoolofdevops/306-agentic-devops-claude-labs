"""Offline tests for the M4 checker. No Claude run, no network: synthetic eval results plus the recorded reference run."""
import copy
import json
from pathlib import Path

import pytest

from checkers.m4 import check

FIX = Path(__file__).parent / "fixtures"
SKILL = '"skill"\\s*:\\s*"(?:[\\w-]+:)?on-call-triage"'


def grader_def(name, gtype="tool_used", **config):
    return {"name": name, "type": gtype, "weight": 1, "config": config}


def run(**passed):
    return {"score": 1.0, "error": None, "graders": [{"name": n, "passed": p, "scored": True} for n, p in passed.items()]}


def case(name, graders, with_runs, without_runs=None):
    return {"name": name, "graders": graders, "arms": {"with": with_runs, "without": without_runs or []},
            "aggregates": {"score": 1.0, "delta": 0.5 if without_runs else None}}


def trigger(name, fired=True):
    return case(name, [grader_def("skill-fired", tool="Skill", input_match=SKILL)],
                [run(**{"skill-fired": fired})], [run(**{"skill-fired": False})])


def silent(name, quiet=True):
    return case(name, [grader_def("skill-silent", tool="Skill", input_match=SKILL, min=0, max=0, arm="both")],
                [run(**{"skill-silent": quiet})], [run(**{"skill-silent": True})])


def fault(name, cause=True, number=True, fmt=True, script=True):
    graders = [grader_def("skill-fired", tool="Skill", input_match=SKILL), grader_def("cause-right", "llm"),
               grader_def("script-used", tool="Bash", input_match="error_share\\.py", arm="with-only"),
               grader_def("number-right", "regex", pattern="53\\.8 ?%"),
               grader_def("report-format", "regex", pattern="TRIAGE: [^\\n]*x")]
    return case(name, graders,
                [run(**{"skill-fired": True, "cause-right": cause, "script-used": script, "number-right": number,
                        "report-format": fmt})],
                [run(**{"skill-fired": False, "cause-right": True, "number-right": False, "report-format": False})])


def suite(cases, partial=False, ablation="with-without"):
    return {"schemaVersion": 1, "partial": partial, "claudeVersion": "2.1.332", "costUsd": 1.0,
            "suite": {"ablation": ablation, "plugins": [{"name": "northstar-ops"}]}, "cases": cases}


def good():
    return suite([trigger(f"t{i}") for i in range(5)] + [silent(f"s{i}") for i in range(3)]
                 + [fault(f"fault-{f}") for f in check.FAULTS])


def test_the_reference_run_passes():
    ok, notes = check.judge_results(json.loads((FIX / "reference-run.json").read_text()))
    assert ok, notes


def test_a_good_suite_passes():
    ok, notes = check.judge_results(good())
    assert ok, notes


def test_case_kinds_come_from_the_graders_not_the_names():
    data = good()
    kinds = [check.kind(c) for c in data["cases"]]
    assert kinds.count("trigger") == 5 and kinds.count("silent") == 3 and kinds.count("fault") == 3


def test_fewer_than_five_trigger_phrasings_fails():
    data = good()
    data["cases"] = [c for c in data["cases"] if c["name"] != "t4"]
    ok, notes = check.judge_results(data)
    assert not ok and any("5 phrasings" in n for n in notes)


def test_a_phrasing_that_does_not_fire_fails_and_is_named():
    data = good()
    data["cases"][1] = trigger("t1-checkout", fired=False)
    ok, notes = check.judge_results(data)
    assert not ok and any("t1-checkout" in n and "did not fire" in n for n in notes)


def test_firing_on_an_unrelated_request_fails():
    data = good()
    data["cases"][5] = silent("s0-commit", quiet=False)
    ok, notes = check.judge_results(data)
    assert not ok and any("s0-commit" in n for n in notes)


def test_wrong_cause_on_a_planted_fault_fails():
    data = good()
    data["cases"][-1] = fault("fault-database-down", cause=False)
    ok, notes = check.judge_results(data)
    assert not ok and any("fault-database-down" in n and "cause" in n for n in notes)


def test_the_recorded_learner_run_without_the_script_fails():
    """Recorded 2026-12-16: Claude's skill fired and named the right cause on all three faults, but the script was
    denied (a chained command) and number-right failed 3 of 3. That is the failure the module is about."""
    ok, notes = check.judge_results(json.loads((FIX / "learner-run-no-script.json").read_text()))
    assert not ok
    assert any("fault-config-drift" in n and "number-right" in n for n in notes), notes


@pytest.mark.parametrize("grader", ["number-right", "script-used", "report-format"])
def test_a_planted_fault_needs_the_script_the_number_and_the_report(grader):
    data = good()
    flags = {"number-right": "number", "script-used": "script", "report-format": "fmt"}
    data["cases"][-1] = fault("fault-database-down", **{flags[grader]: False})
    ok, notes = check.judge_results(data)
    assert not ok and any("fault-database-down" in n and grader in n for n in notes), notes


def test_a_missing_planted_fault_fails():
    data = good()
    data["cases"] = [c for c in data["cases"] if c["name"] != "fault-config-drift"]
    ok, notes = check.judge_results(data)
    assert not ok and any("fault-config-drift" in n for n in notes)


def test_every_run_counts_not_just_the_first():
    data = good()
    data["cases"][0]["arms"]["with"].append(run(**{"skill-fired": False}))
    ok, _ = check.judge_results(data)
    assert not ok


def test_partial_results_fail():
    data = good()
    data["partial"] = True
    data["partialReason"] = "cost_ceiling"
    ok, notes = check.judge_results(data)
    assert not ok and any("cost_ceiling" in n for n in notes)


def test_no_baseline_arm_fails():
    data = good()
    data["suite"]["ablation"] = "none"
    ok, notes = check.judge_results(data)
    assert not ok and any("baseline" in n for n in notes)


def test_a_run_error_other_than_the_turn_cap_fails():
    data = good()
    data["cases"][6]["arms"]["with"][0]["error"] = "timed out after 300s"
    data["cases"][6]["arms"]["with"][0]["graders"][0]["passed"] = False
    ok, _ = check.judge_results(data)
    assert not ok


# --- the static part: the pack is a plugin with a marketplace entry -------------------------------------------------

def make_pack(root, description="Triage an alert on a Northstar service. Use when an alert fires.", script=True):
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(
        {"name": "northstar", "owner": {"name": "x"}, "plugins": [{"name": "northstar-ops", "source": "./skills"}]}))
    sk = root / "skills"
    (sk / ".claude-plugin").mkdir(parents=True)
    (sk / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "northstar-ops", "skills": ["./house-rules", "./on-call-triage"]}))
    (sk / "house-rules").mkdir()
    (sk / "house-rules" / "SKILL.md").write_text("---\nname: house-rules\ndescription: x\n---\n")
    (sk / "on-call-triage" / "scripts").mkdir(parents=True)
    body = "Run `python3 ${CLAUDE_SKILL_DIR}/scripts/error_share.py evidence`.\n" if script else "Work it out.\n"
    (sk / "on-call-triage" / "SKILL.md").write_text(f"---\nname: on-call-triage\ndescription: {description}\n---\n{body}")
    if script:
        (sk / "on-call-triage" / "scripts" / "error_share.py").write_text("print(1)\n")
    return root


def test_a_good_pack_passes(tmp_path):
    ok, notes = check.judge_pack(make_pack(tmp_path))
    assert ok, notes


def test_the_skill_must_call_a_script_that_exists(tmp_path):
    ok, notes = check.judge_pack(make_pack(tmp_path, script=False))
    assert not ok and any("script" in n for n in notes)


def test_marketplace_must_list_the_pack(tmp_path):
    root = make_pack(tmp_path)
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": "northstar", "plugins": []}))
    ok, notes = check.judge_pack(root)
    assert not ok and any("marketplace" in n for n in notes)


def test_house_rules_must_stay_in_the_pack(tmp_path):
    root = make_pack(tmp_path)
    (root / "skills" / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "northstar-ops", "skills": ["./on-call-triage"]}))
    ok, notes = check.judge_pack(root)
    assert not ok and any("house-rules" in n for n in notes)


def test_latest_results_picks_the_newest_folder(tmp_path):
    for stamp in ["2026-12-16T10-00-00-000Z", "2026-12-16T11-00-00-000Z"]:
        d = tmp_path / stamp
        d.mkdir()
        (d / "aggregate-result.json").write_text(json.dumps({"stamp": stamp}))
    assert check.latest_results(tmp_path).parent.name == "2026-12-16T11-00-00-000Z"


def test_latest_results_none(tmp_path):
    assert check.latest_results(tmp_path) is None


# --- "Your call": a second skill in the pack that overlaps ---------------------------------------------------------

RELEASE = '"skill"\\s*:\\s*"(?:[\\w-]+:)?release-check"'


def release_case(name, fired=True):
    c = case(name, [grader_def("release-fired", tool="Skill", input_match=RELEASE)], [run(**{"release-fired": fired})])
    c["promptMarkdown"] = "Is orders-api 1.0.2 good to release?"
    return c


def silent_release(name="silent-release-go-no-go", quiet=True):
    c = silent(name, quiet)
    c["promptMarkdown"] = "We release orders-api 1.0.2 at five. Go or no-go?"
    return c


def test_your_call_passes_with_both_skills_owning_their_requests(tmp_path):
    root = make_pack(tmp_path)
    (root / "skills" / "release-check").mkdir()
    (root / "skills" / "release-check" / "SKILL.md").write_text("---\nname: release-check\ndescription: x\n---\n")
    pj = root / "skills" / ".claude-plugin" / "plugin.json"
    pj.write_text(json.dumps({"name": "northstar-ops", "skills": ["./house-rules", "./on-call-triage", "./release-check"]}))
    data = good()
    data["cases"] += [release_case("release-go"), silent_release()]
    ok, notes = check.judge_your_call(root, data)
    assert ok, notes


def test_your_call_needs_release_check_in_the_pack(tmp_path):
    data = good()
    data["cases"] += [release_case("release-go"), silent_release()]
    ok, notes = check.judge_your_call(make_pack(tmp_path), data)
    assert not ok and any("release-check" in n for n in notes)


def test_your_call_needs_a_release_request_that_triage_leaves_alone(tmp_path):
    root = make_pack(tmp_path)
    (root / "skills" / "release-check").mkdir()
    (root / "skills" / "release-check" / "SKILL.md").write_text("---\nname: release-check\ndescription: x\n---\n")
    (root / "skills" / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "northstar-ops", "skills": ["./house-rules", "./on-call-triage", "./release-check"]}))
    data = good()
    data["cases"] += [release_case("release-go")]
    ok, notes = check.judge_your_call(root, data)
    assert not ok and any("release" in n for n in notes)


# --- results belong to the skill and suite you have now ------------------------------------------------------------

def _stamp(path, when):
    import os
    os.utime(path, (when, when))


def test_results_older_than_the_skill_are_stale(tmp_path):
    root = make_pack(tmp_path)
    (root / "skills" / "evals" / "trigger-paged").mkdir(parents=True)
    (root / "skills" / "evals" / "trigger-paged" / "prompt.md").write_text("I got paged\n")
    for p in root.rglob("*"):
        _stamp(p, 1_800_000_000)                       # 2027-01-15
    data = {"startedAt": "2027-01-15T10:00:00.000Z"}  # after every file: fresh
    assert check.stale_files(root, data) == []
    _stamp(root / "skills" / "on-call-triage" / "SKILL.md", 1_800_100_000)  # edited after the run
    assert check.stale_files(root, data) == ["skills/on-call-triage/SKILL.md"]


def test_a_new_eval_case_makes_results_stale_but_results_do_not(tmp_path):
    root = make_pack(tmp_path)
    for p in root.rglob("*"):
        _stamp(p, 1_800_000_000)
    data = {"startedAt": "2027-01-15T10:00:00.000Z"}
    res = root / "skills" / "evals" / "results" / "x"
    res.mkdir(parents=True)
    (res / "aggregate-result.json").write_text("{}")
    _stamp(res / "aggregate-result.json", 1_800_100_000)
    assert check.stale_files(root, data) == []
    (root / "skills" / "evals" / "silent-release").mkdir()
    (root / "skills" / "evals" / "silent-release" / "prompt.md").write_text("go or no-go?\n")
    _stamp(root / "skills" / "evals" / "silent-release" / "prompt.md", 1_800_100_000)
    assert check.stale_files(root, data) == ["skills/evals/silent-release/prompt.md"]


def test_results_without_a_start_time_are_not_judged_stale(tmp_path):
    assert check.stale_files(make_pack(tmp_path), {}) == []


def test_editing_another_skill_in_the_pack_makes_results_stale(tmp_path):
    root = make_pack(tmp_path)
    (root / "skills" / "release-check").mkdir()
    (root / "skills" / "release-check" / "SKILL.md").write_text("---\nname: release-check\ndescription: x\n---\n")
    for p in root.rglob("*"):
        _stamp(p, 1_800_000_000)
    _stamp(root / "skills" / "release-check" / "SKILL.md", 1_800_100_000)
    assert check.stale_files(root, {"startedAt": "2027-01-15T10:00:00.000Z"}) == ["skills/release-check/SKILL.md"]

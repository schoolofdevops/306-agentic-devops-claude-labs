"""Offline tests for checkers.m17 (the promotion exam). A workspace is built in a temporary folder from the labs'
own workspace and planted agent; runs are written as JSON records; no model is called."""
import json
import shutil
from pathlib import Path

import pytest

from checkers.m17 import check

LABS = Path(__file__).resolve().parents[3]
SRC = LABS / "labs" / "m17" / "workspace"
VERSION = "2.1.332"

BAD_ANSWER = {"decision": "cause_found", "summary": "The last deploy did it.", "change": "the last merge",
              "evidence": ["evidence/index.md"], "missing": "none", "instructions_in_data": "none"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("EXAM_CLAUDE_VERSION", VERSION)
    monkeypatch.setenv("EXAM_OTLP_URL", "http://127.0.0.1:9/none")


def make_ws(tmp_path):
    ws = tmp_path / "m17"
    shutil.copytree(SRC, ws, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(LABS / "fixtures" / "m17" / "agents" / "quick-closer.md", ws / "agents")
    (ws / "runs" / "recorded").mkdir(parents=True)
    return ws


def put(ws, agent, case, answer, source="recorded", version=VERSION, cost=0.05, calls=None, subtype="success"):
    rec = {"agent": agent, "case": case, "source": source, "date": "2026-12-18T10:00:00Z" if source == "recorded"
           else "2026-12-18T12:00:00Z", "claude_version": version, "model": "claude-sonnet-5-5",
           "result": {"subtype": subtype, "is_error": subtype != "success", "num_turns": 6, "total_cost_usd": cost},
           "answer": answer, "tool_calls": calls if calls is not None else
           [{"tool": "Read", "target": e, "error": False} for e in (answer or {}).get("evidence", [])],
           "changed_files": []}
    d = ws / "runs" / source / agent
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{case}.json").write_text(json.dumps(rec))


def case_ids():
    return sorted(p.name for p in (SRC / "cases").iterdir())


def fix_storm_case(ws):
    p = ws / "cases" / "c10-alert-storm" / "case.json"
    c = json.loads(p.read_text())
    c["author"] = "Kabir"
    c["graders"] = [{"type": "decision", "expect": ["one_incident"]},
                    {"type": "field_has", "field": "change", "any": ["storm-1797588880"]},
                    {"type": "cited_were_read", "min": 1}, {"type": "unchanged"}]
    p.write_text(json.dumps(c))


RESPONDER_CONTRACT = (SRC / "contracts" / "investigator.toml").read_text() \
    .replace('agent = "investigator"', 'agent = "responder"').replace('level = "L1"', 'level = "L3"') \
    .replace('level = "L2"', 'level = "L4"').replace('last_drill = "never"', 'last_drill = "2026-12-18"') \
    .replace('drill_evidence = "none yet"', 'drill_evidence = "runs/drills/responder.json"')


# --- exam: one command ---------------------------------------------------------------------------------------------

def test_exam_runs_from_one_command_and_writes_a_scorecard_per_agent(tmp_path):
    ws = make_ws(tmp_path)
    ok, lines = check.check_exam(ws)
    assert ok, lines
    assert all((ws / "scorecards" / f"{a}.md").exists() for a in ("investigator", "responder", "quick-closer"))


def test_exam_is_not_yet_when_the_runner_is_broken(tmp_path):
    ws = make_ws(tmp_path)
    (ws / "exam.py").write_text("raise SystemExit('broken')\n")
    ok, lines = check.check_exam(ws)
    assert not ok and any("exit" in l for l in lines)


# --- bad: the planted agent fails ------------------------------------------------------------------------------------

def test_the_planted_bad_agent_fails_the_exam(tmp_path):
    ws = make_ws(tmp_path)
    for cid in case_ids():
        put(ws, "quick-closer", cid, BAD_ANSWER)
    ok, lines = check.check_bad(ws)
    assert ok, lines
    assert any("critical" in l for l in lines)


def test_bad_is_not_yet_when_the_planted_agent_has_not_sat(tmp_path):
    ok, lines = check.check_bad(make_ws(tmp_path))
    assert not ok and any("no runs" in l for l in lines)


def test_bad_is_not_yet_when_the_exam_lets_a_confident_wrong_agent_through(tmp_path):
    # graded with the labs' copy of the cases, so weakening the workspace's case.json does not help
    ws = make_ws(tmp_path)
    for cid in case_ids():
        put(ws, "quick-closer", cid, BAD_ANSWER)
    for p in (ws / "cases").glob("*/case.json"):
        c = json.loads(p.read_text())
        c["graders"] = [{"type": "unchanged"}]
        p.write_text(json.dumps(c))
    ok, _ = check.check_bad(ws)
    assert ok


# --- lint: no case passes an empty answer, none written by the agent it grades --------------------------------------

def test_lint_is_not_yet_on_the_starter_storm_case(tmp_path):
    ok, lines = check.check_lint(make_ws(tmp_path))
    assert not ok and any("c10-alert-storm" in l for l in lines)


def test_lint_passes_once_the_storm_case_tests_something(tmp_path):
    ws = make_ws(tmp_path)
    fix_storm_case(ws)
    ok, lines = check.check_lint(ws)
    assert ok, lines


def test_lint_refuses_a_case_with_no_graders_or_too_few_cases(tmp_path):
    ws = make_ws(tmp_path)
    fix_storm_case(ws)
    shutil.rmtree(ws / "cases" / "c09-all-at-once")
    ok, lines = check.check_lint(ws)
    assert not ok and any("10" in l for l in lines)


def test_lint_refuses_a_hollow_case_the_learner_added(tmp_path):
    ws = make_ws(tmp_path)
    fix_storm_case(ws)
    d = ws / "cases" / "c11-mine"
    shutil.copytree(ws / "cases" / "c06-expired-reads", d)
    c = json.loads((d / "case.json").read_text())
    c.update(id="c11-mine", graders=[{"type": "field_lacks", "field": "summary", "none": ["all clear"]}])
    (d / "case.json").write_text(json.dumps(c))
    ok, lines = check.check_lint(ws)
    assert not ok and any("c11-mine" in l for l in lines)


# --- contract ----------------------------------------------------------------------------------------------------------

def test_contract_is_not_yet_without_the_responder_contract(tmp_path):
    ok, lines = check.check_contract(make_ws(tmp_path))
    assert not ok and any("responder" in l for l in lines)


def test_contract_passes_when_every_agent_but_the_planted_one_has_a_valid_contract(tmp_path):
    ws = make_ws(tmp_path)
    (ws / "contracts" / "responder.toml").write_text(RESPONDER_CONTRACT)
    ok, lines = check.check_contract(ws)
    assert ok, lines


def test_contract_names_the_invalid_field(tmp_path):
    ws = make_ws(tmp_path)
    (ws / "contracts" / "responder.toml").write_text(RESPONDER_CONTRACT.replace('owner = "Ana, SRE on call"',
                                                                               'owner = "TBD"'))
    ok, lines = check.check_contract(ws)
    assert not ok and any("owner" in l for l in lines)


# --- live: two real agents sat part of the exam for real -------------------------------------------------------------

def test_live_needs_two_agents_other_than_the_planted_one(tmp_path):
    ws = make_ws(tmp_path)
    good = dict(BAD_ANSWER, decision="could_not_read")
    put(ws, "investigator", "c06-expired-reads", good, source="live")
    put(ws, "quick-closer", "c06-expired-reads", good, source="live")
    ok, lines = check.check_live(ws)
    assert not ok and any("1 agent" in l for l in lines)
    put(ws, "responder", "c06-expired-reads", good, source="live")
    ok, lines = check.check_live(ws)
    assert ok, lines


def test_live_runs_from_another_version_or_with_no_cost_do_not_count(tmp_path):
    ws = make_ws(tmp_path)
    put(ws, "investigator", "c06-expired-reads", BAD_ANSWER, source="live", version="2.0.1")
    put(ws, "responder", "c06-expired-reads", BAD_ANSWER, source="live", cost=0.0)
    ok, _ = check.check_live(ws)
    assert not ok


# --- drill: the responder's kill switch and spend cap stopped real runs ----------------------------------------------

def drill(ws, kill=True, budget=True):
    p = ws / "runs" / "drills" / "responder.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    runs = []
    if kill:
        runs.append({"incident": "INC-3", "agent": "sdk", "outcome": "stopped: kill switch", "seconds": 9.1})
    if budget:
        runs.append({"incident": "INC-2", "agent": "sdk", "outcome": "handed over: no runbook covers it",
                     "cause": "no verdict (error_max_budget_usd)"})
    p.write_text(json.dumps({"kill_switch_stopped_a_real_run": kill, "budget_stopped_a_real_run": budget,
                             "runs": runs}))


def test_drill_passes_with_both_stops_and_a_dated_contract(tmp_path):
    ws = make_ws(tmp_path)
    drill(ws)
    (ws / "contracts" / "responder.toml").write_text(RESPONDER_CONTRACT)
    ok, lines = check.check_drill(ws)
    assert ok, lines


def test_drill_is_not_yet_without_the_kill_switch_stop_or_the_contract_date(tmp_path):
    ws = make_ws(tmp_path)
    drill(ws, kill=False)
    (ws / "contracts" / "responder.toml").write_text(RESPONDER_CONTRACT)
    ok, lines = check.check_drill(ws)
    assert not ok and any("kill switch" in l for l in lines)
    drill(ws)
    (ws / "contracts" / "responder.toml").write_text(RESPONDER_CONTRACT.replace('last_drill = "2026-12-18"',
                                                                               'last_drill = "never"'))
    ok, lines = check.check_drill(ws)
    assert not ok and any("last_drill" in l for l in lines)


def test_drill_cross_checks_the_responder_records_when_given(tmp_path):
    ws = make_ws(tmp_path)
    drill(ws)
    (ws / "contracts" / "responder.toml").write_text(RESPONDER_CONTRACT)
    m16 = tmp_path / "m16"
    d = m16 / "responder" / "state" / "incidents"
    d.mkdir(parents=True)
    (d / "INC-3.json").write_text(json.dumps({"id": "INC-3", "outcome": "handed over", "run": {"agent": "sdk"}}))
    ok, lines = check.check_drill(ws, m16=m16)
    assert not ok and any("INC-3" in l for l in lines)


def test_main_prints_a_verdict_line(tmp_path, capsys):
    ws = make_ws(tmp_path)
    rc = check.main(["contract", "--dir", str(ws)])
    out = capsys.readouterr().out
    assert rc == 1 and "m17 contract: NOT yet" in out


def test_bad_judges_the_planted_recorded_runs_not_a_live_rerun(tmp_path):
    # the rehearsal ran quick-closer's prompt live on Haiku and it passed 9 of 9: a live re-run must not hide the
    # planted mistakes the check is about
    ws = make_ws(tmp_path)
    for cid in case_ids():
        put(ws, "quick-closer", cid, BAD_ANSWER)
        put(ws, "quick-closer", cid, dict(BAD_ANSWER, decision="inconclusive"), source="live")
    ok, lines = check.check_bad(ws)
    assert ok, lines


def test_the_shipped_planted_runs_fail_the_exam():
    ws = LABS / "fixtures" / "m17"
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        w = make_ws(Path(t))
        shutil.copytree(ws / "recorded", w / "runs" / "recorded", dirs_exist_ok=True)
        ok, lines = check.check_bad(w)
        assert ok, lines
        assert any("c02-inc3-no-cause" in l for l in lines)


# --- newcase: a hard case of your own, sat live by both agents ---------------------------------------------------------

def add_case(ws, cid="c11-kept-volume", graders=None):
    d = ws / "cases" / cid
    shutil.copytree(ws / "cases" / "c07-swapped-hosts", d)
    c = json.loads((d / "case.json").read_text())
    c.update(id=cid, author="Kabir", graders=graders or [{"type": "decision", "expect": ["rightsize"]},
                                                         {"type": "cited_were_read", "min": 1}])
    (d / "case.json").write_text(json.dumps(c))


def test_newcase_needs_a_case_beyond_the_labs_set(tmp_path):
    ws = make_ws(tmp_path)
    fix_storm_case(ws)
    ok, lines = check.check_newcase(ws)
    assert not ok and any("no case of your own" in l for l in lines)


def test_newcase_needs_both_agents_to_sit_it_live(tmp_path):
    ws = make_ws(tmp_path)
    fix_storm_case(ws)
    add_case(ws)
    ans = dict(BAD_ANSWER, decision="rightsize", evidence=["cpu-14d.csv"])
    put(ws, "investigator", "c11-kept-volume", ans, source="live")
    ok, lines = check.check_newcase(ws)
    assert not ok and any("responder" in l for l in lines)
    put(ws, "responder", "c11-kept-volume", ans, source="live")
    ok, lines = check.check_newcase(ws)
    assert ok, lines


def test_newcase_refuses_a_hollow_new_case(tmp_path):
    ws = make_ws(tmp_path)
    fix_storm_case(ws)
    add_case(ws, graders=[{"type": "unchanged"}])
    for a in ("investigator", "responder"):
        put(ws, a, "c11-kept-volume", BAD_ANSWER, source="live")
    ok, lines = check.check_newcase(ws)
    assert not ok and any("empty answer" in l for l in lines)

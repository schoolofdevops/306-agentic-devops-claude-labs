"""Offline tests for labs/m4/procedure.py: what counts as the 'procedure' of a recorded run."""
import importlib.util
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("procedure", HERE.parent / "procedure.py")
procedure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(procedure)


def tool(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


RESULT = {"type": "result", "total_cost_usd": 0.1234, "num_turns": 6,
          "result": "TRIAGE: orders-api · config-drift · 23:07 UTC\n1. Probes: x\n2. Errors in the window: y\n\nSome prose\n## Next steps\n- a"}


def test_steps_are_runbook_labels_in_first_seen_order():
    events = [
        tool("Skill", skill="northstar-ops:on-call-triage"),
        tool("Read", file_path="/w/evidence/probes.txt"),
        tool("Bash", command="python3 /x/on-call-triage/scripts/error_share.py evidence"),
        tool("Read", file_path="/w/evidence/info.txt"),
        tool("Read", file_path="/w/evidence/orders-api.log"),
        tool("Read", file_path="/w/evidence/inventory-api.log"),
        RESULT,
    ]
    run = procedure.summarise(events)
    assert run["steps"] == ["skill", "probes", "errors:script", "versions", "logs"]
    assert run["cost_usd"] == 0.1234


def test_hand_arithmetic_is_labelled_differently_from_the_script():
    events = [tool("Read", file_path="/w/evidence/orders-api.t1.prom"),
              tool("Bash", command="python3 -c 'print(14/26)'"), RESULT]
    assert procedure.summarise(events)["steps"] == ["errors:read-counters", "errors:own-code"]


def test_report_sections_are_numbered_lines_and_headings():
    run = procedure.summarise([RESULT])
    assert run["sections"] == ["TRIAGE:", "1. Probes", "2. Errors in the window", "## Next steps"]


def test_read_jsonl(tmp_path):
    f = tmp_path / "run.jsonl"
    f.write_text("\n".join(json.dumps(e) for e in [tool("Read", file_path="evidence/probes.txt"), RESULT]) + "\n")
    assert procedure.summarise(procedure.read_jsonl(f))["steps"] == ["probes"]


def test_one_command_reading_several_files_takes_each_step_in_order():
    events = [tool("Bash", command="cat info.txt inventory-api.log probes.txt window.json"), RESULT]
    assert procedure.summarise(events)["steps"] == ["versions", "logs", "probes"]


def test_glob_over_the_evidence_is_read_everything():
    events = [tool("Bash", command="cd evidence && ls -la && head -c 3000 *"), RESULT]
    assert procedure.summarise(events)["steps"] == ["read-everything"]


def test_section_with_a_parenthesis_keeps_its_name():
    r = dict(RESULT, result="2. Errors in the window (30 s, from the script): x")
    assert procedure.summarise([r])["sections"] == ["2. Errors in the window"]


def test_counting_bytes_of_every_file_is_not_reading_them():
    events = [tool("Bash", command="cd evidence && ls -la && wc -c *"), RESULT]
    assert procedure.summarise(events)["steps"] == ["other:Bash"]


def test_the_resolved_model_is_recorded_not_just_the_alias():
    init = {"type": "system", "subtype": "init", "model": "claude-sonnet-5-5"}
    run = procedure.summarise([init, tool("Read", file_path="/w/evidence/probes.txt"), RESULT])
    assert run["model"] == "claude-sonnet-5-5"


def test_the_model_is_printed_with_each_run(tmp_path, capsys):
    p = tmp_path / "run-1.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in [
        {"type": "system", "subtype": "init", "model": "claude-sonnet-5-5"},
        tool("Read", file_path="/w/evidence/probes.txt"), RESULT]))
    procedure.main([str(p)])
    assert "run-1  (6 turns, 0.12 USD, claude-sonnet-5-5)" in capsys.readouterr().out

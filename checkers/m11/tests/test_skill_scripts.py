"""Offline tests for the incident-investigator skill's scripts: the collector's read-only gate, evidence numbering
and series format, and the report form check."""
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / "skills" / "incident-investigator" / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


collect = load("collect")
check_report = load("check_report")


@pytest.mark.parametrize("cmd", [
    ["kubectl", "get", "pods", "-n", "northstar"],
    ["kubectl", "-n", "northstar", "describe", "pod", "x"],
    ["kubectl", "logs", "x", "--previous"],
    ["git", "-C", ".", "log", "gitops/main"],
    ["git", "show", "abc1234"],
])
def test_read_only_commands_allowed(cmd):
    assert collect.is_read_only(cmd)


@pytest.mark.parametrize("cmd", [
    ["kubectl", "delete", "pod", "x"],
    ["kubectl", "-n", "northstar", "rollout", "undo", "rollout/inventory-api"],
    ["kubectl", "get", "pods", "&&", "kubectl", "delete", "pod", "x"],
    ["kubectl", "exec", "x", "--", "sh"],
    ["git", "revert", "-m", "1", "abc"],
    ["git", "push", "gitops", "main"],
    ["curl", "-X", "POST", "http://x"],
    ["bash", "-c", "kubectl get pods"],
    [],
])
def test_other_commands_refused(cmd):
    assert not collect.is_read_only(cmd)


def test_evidence_numbers_continue(tmp_path):
    ev = collect.Evidence(tmp_path / "INC-1")
    assert ev.save("alerts", "q1", "cmd1", "body") == "E01"
    assert ev.save("pods", "q2", "cmd2", "body") == "E02"
    again = collect.Evidence(tmp_path / "INC-1")
    assert again.save("after the fix", "q3", "cmd3", "body") == "E03"
    text = (tmp_path / "INC-1" / "evidence" / "E03-after-the-fix.txt").read_text()
    assert text.startswith("# E03 after the fix\n# question: q3\n# command: cmd3\n# collected: ")
    index = (tmp_path / "INC-1" / "evidence" / "index.md").read_text()
    assert index.count("| E0") == 3


def test_series_runs_collapse_and_bytes_show_as_mi():
    result = [{"metric": {"__name__": "process_resident_memory_bytes", "pod": "p1", "instance": "10.0.0.1:8081"},
               "values": [[1766052000, "10485760"], [1766052015, "10485760"], [1766052030, "20971520"]]}]
    out = collect.format_series(result, 15, as_bytes=True)
    assert '{pod="p1"}' in out and "instance" not in out
    assert "10:00:00Z..10:00:15Z=10.0Mi" in out and "10:00:30Z=20.0Mi" in out


def test_series_unix_times_show_as_clock_times():
    result = [{"metric": {"pod": "p1"}, "values": [[1766052000, "1766051000.5"]]}]
    assert "=09:43:20Z" in collect.format_series(result, 15)


def test_series_no_data():
    assert "no data" in collect.format_series([], 15)


def test_queries_toml_ships_parseable():
    qs = collect.load_queries()
    assert {q["name"] for q in qs} >= {"stock-read-rate", "process-start-by-pod"}


def test_parse_since():
    assert collect.parse_since("30m").total_seconds() == 1800
    with pytest.raises(SystemExit):
        collect.parse_since("half an hour")


def test_check_report_template_is_not_a_report(tmp_path):
    tpl = SCRIPTS.parent / "templates" / "report.md"
    (tmp_path / "report.md").write_text(tpl.read_text())
    problems, _ = check_report.check(tmp_path / "report.md")
    assert problems  # placeholders, a link to a file that does not exist


def test_events_in_window_keeps_rows_from_the_start():
    from datetime import datetime, timezone
    table = ("LAST                   FIRST   TYPE\n"
             "2026-12-18T05:00:04Z   x       Normal\n"
             "2026-12-18T05:10:00Z   x       Warning\n"
             "<none>                 x       Normal")
    out = collect.events_in_window(table, datetime(2026, 12, 18, 5, 5, tzinfo=timezone.utc))
    assert "05:00:04Z" not in out and "05:10:00Z" in out and "<none>" in out
    empty = collect.events_in_window(table.splitlines()[0] + "\n" + table.splitlines()[1],
                                     datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc))
    assert "no events in the window" in empty


def test_logs_command_reads_the_ended_container_after_a_restart():
    assert collect.logs_cmd("p1", restarted=True) == ["kubectl", "logs", "p1", "-n", "northstar", "--timestamps",
                                                       "--tail=12", "--previous"]
    assert "--previous" not in collect.logs_cmd("p1", restarted=False)

"""night.py: the heartbeat line and the local issue store, from a headless run's JSON result."""
import json

import pytest

from .scripts import load

night = load("labs/m15/workspace/tools/night.py")

CHECKS = [{"name": n, "resources_read": 3, "error": None} for n in ("open_ingress", "public_bucket", "unused_key", "drift")]


def finding(check="open_ingress", rid="sg-1", port=22, title="SSH open to the internet"):
    return {"check": check, "resource_id": rid, "port": port, "severity": "high", "title": title,
            "evidence": "aws ec2 describe-security-groups ...", "proposed_fix": "remove the rule"}


def result(findings=(), checks=CHECKS, is_error=False, cost=0.21, structured=True, denials=()):
    r = {"type": "result", "subtype": "success", "is_error": is_error, "total_cost_usd": cost,
         "permission_denials": list(denials), "result": "done"}
    if structured:
        r["structured_output"] = {"checks": checks, "findings": list(findings)}
    return r


def run(tmp_path, res, label="2026-12-18T0100Z"):
    ws = tmp_path
    (ws / "runs").mkdir(exist_ok=True)
    p = ws / "runs" / f"security-{label}.json"
    p.write_text(json.dumps(res))
    code = night.main(["security", str(p), label], ws=ws)
    return code, (ws / "runs" / "heartbeat.log").read_text().splitlines()[-1]


def test_identity_ignores_the_title_and_the_evidence():
    a = finding(title="SSH open to the world")
    b = finding(title="Port 22 reachable from 0.0.0.0/0")
    assert night.issue_id(a) == night.issue_id(b)
    assert night.issue_id(a) != night.issue_id(finding(port=3389))


def test_a_clean_run_files_each_finding_once(tmp_path):
    code, line = run(tmp_path, result([finding(), finding("public_bucket", "northstar-exports", None)]))
    assert code == 0
    assert " security OK " in line and "findings=2 new=2" in line
    assert len(list((tmp_path / "issues").glob("SEC-*.md"))) == 2


def test_the_second_night_files_nothing_new_and_counts_nights(tmp_path):
    run(tmp_path, result([finding()]), "n1")
    code, line = run(tmp_path, result([finding(title="different words")]), "n2")
    assert code == 0 and "new=0" in line and "open=1" in line
    issues = list((tmp_path / "issues").glob("SEC-*.md"))
    assert len(issues) == 1
    text = issues[0].read_text()
    assert "nights_seen: 2" in text and "first_seen: n1" in text and "last_seen: n2" in text


def test_a_check_that_read_nothing_fails_the_night(tmp_path):
    checks = [dict(c) for c in CHECKS]
    checks[0]["resources_read"] = 0
    code, line = run(tmp_path, result([], checks))
    assert code == 1 and "FAILED" in line and "open_ingress read 0" in line


def test_a_check_with_an_error_fails_the_night(tmp_path):
    checks = [dict(c) for c in CHECKS]
    checks[2]["error"] = "Credentials were refreshed, but the refreshed credentials are still expired."
    code, line = run(tmp_path, result([], checks))
    assert code == 1 and "unused_key: Credentials were refreshed" in line


def test_a_missing_check_fails_the_night(tmp_path):
    code, line = run(tmp_path, result([], CHECKS[:3]))
    assert code == 1 and "drift not reported" in line


def test_no_structured_output_fails_the_night(tmp_path):
    code, line = run(tmp_path, result(structured=False))
    assert code == 1 and "no structured output" in line


def test_an_error_result_fails_the_night(tmp_path):
    code, line = run(tmp_path, result(is_error=True))
    assert code == 1 and "FAILED" in line


def test_a_failed_night_files_nothing(tmp_path):
    checks = [dict(c) for c in CHECKS]
    checks[0]["resources_read"] = 0
    run(tmp_path, result([finding()], checks))
    assert not list((tmp_path / "issues").glob("*.md")) if (tmp_path / "issues").exists() else True


def test_the_heartbeat_shows_cost_and_denials(tmp_path):
    code, line = run(tmp_path, result([finding()], cost=0.2345, denials=[{"tool_name": "Bash"}]))
    assert "cost=0.2345USD" in line and "denied=1" in line


def test_fail_records_a_failed_night_without_a_run(tmp_path):
    code = night.main(["fail", "security", "n1", "credentials: expired"], ws=tmp_path)
    line = (tmp_path / "runs" / "heartbeat.log").read_text().splitlines()[-1]
    assert code == 1 and line.startswith("n1 security FAILED") and "credentials: expired" in line


def test_file_only_mode_is_the_first_wrapper(tmp_path):
    """The first version of the wrapper only files what it gets: no checks, no heartbeat."""
    (tmp_path / "runs").mkdir()
    p = tmp_path / "runs" / "first.json"
    p.write_text(json.dumps({"is_error": False, "total_cost_usd": 0.1, "structured_output": {"findings": []}}))
    assert night.main(["file", str(p), "n0"], ws=tmp_path) == 0


def test_list_prints_the_issue_store(tmp_path, capsys):
    run(tmp_path, result([finding(), finding("unused_key", "ci-legacy", None, "Key never used")]))
    capsys.readouterr()
    night.main(["list"], ws=tmp_path)
    out = capsys.readouterr().out
    assert "unused_key" in out and "ci-legacy" in out and "open" in out


COST_CHECKS = [{"name": n, "resources_read": 2, "error": None} for n in ("idle_volume", "idle_address", "oversized", "missing_tags")]


def cost_result(checks=COST_CHECKS, total="92.18"):
    return {"is_error": False, "total_cost_usd": 0.31, "permission_denials": [], "structured_output": {
        "checks": checks, "summary": "Three changes save 92.18 USD a month.",
        "findings": [{"category": "idle_volume", "resource_id": "vol-1", "name": "old", "detail": "200 GB gp3",
                      "recommendation": "delete", "risk": "data"}],
        "savings_table": "| resource | ... |\n\nTotal saving: 92.18 USD a month", "total_monthly_usd": total}}


def test_cost_writes_the_report_and_a_heartbeat(tmp_path):
    (tmp_path / "runs").mkdir()
    p = tmp_path / "runs" / "cost-w51.json"
    p.write_text(json.dumps(cost_result()))
    assert night.main(["cost", str(p), "2026-W51"], ws=tmp_path) == 0
    rep = (tmp_path / "reports" / "savings-2026-W51.md").read_text()
    assert "Total saving: 92.18 USD a month" in rep and "vol-1" in rep and "data" in rep
    line = (tmp_path / "runs" / "heartbeat.log").read_text().splitlines()[-1]
    assert " cost OK " in line and "saving=92.18USD" in line


def test_cost_fails_when_a_check_read_nothing(tmp_path):
    (tmp_path / "runs").mkdir()
    checks = [dict(c) for c in COST_CHECKS]
    checks[2]["resources_read"] = 0
    p = tmp_path / "runs" / "cost.json"
    p.write_text(json.dumps(cost_result(checks)))
    assert night.main(["cost", str(p), "w"], ws=tmp_path) == 1


def test_cost_fails_when_the_total_is_not_the_tables(tmp_path):
    (tmp_path / "runs").mkdir()
    p = tmp_path / "runs" / "cost.json"
    p.write_text(json.dumps(cost_result(total="95.00")))
    assert night.main(["cost", str(p), "w"], ws=tmp_path) == 1
    assert "does not match" in (tmp_path / "runs" / "heartbeat.log").read_text()


def test_health_writes_the_morning_report(tmp_path):
    (tmp_path / "runs").mkdir()
    p = tmp_path / "runs" / "morning.json"
    p.write_text(json.dumps({"is_error": False, "total_cost_usd": 0.02, "structured_output": {
        "status": "amber", "hosts_running": 3, "hosts_total": 3, "lines": ["3 of 3 hosts running", "4 issues open"]}}))
    assert night.main(["health", str(p), "2026-12-18"], ws=tmp_path) == 0
    assert "4 issues open" in (tmp_path / "reports" / "morning-2026-12-18.md").read_text()
    line = (tmp_path / "runs" / "heartbeat.log").read_text().splitlines()[-1]
    assert " morning OK " in line and "status=amber" in line and "hosts=3/3" in line


def test_cost_accepts_the_total_written_with_its_unit(tmp_path):
    (tmp_path / "runs").mkdir()
    p = tmp_path / "runs" / "cost.json"
    p.write_text(json.dumps(cost_result(total="92.18 USD a month")))
    assert night.main(["cost", str(p), "w"], ws=tmp_path) == 0


def test_only_open_ingress_findings_carry_a_port_in_their_identity(tmp_path):
    """Review run 2026-12-18: on night 3 Haiku gave the drift finding port 3389, and it was filed a second time."""
    run(tmp_path, result([finding("drift", "aws_security_group.app", None, "drift")]), "n1")
    code, line = run(tmp_path, result([finding("drift", "aws_security_group.app", 3389, "drift on 3389")]), "n2")
    assert "new=0" in line
    files = list((tmp_path / "issues").glob("SEC-*.md"))
    assert len(files) == 1 and "port: \n" in files[0].read_text()

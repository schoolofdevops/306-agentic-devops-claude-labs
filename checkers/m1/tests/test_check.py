"""Offline tests for the M1 environment checker. No Docker, no network, no Claude."""
import pytest

from checkers.m1.check import (
    TOOLS,
    parse_version,
    meets_min,
    judge_tool,
    judge_services,
    judge_answer,
)


# --- versions -----------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("2.1.332 (Claude Code)", (2, 1, 332)),
    ("git version 2.39.5 (Apple Git-154)", (2, 39, 5)),
    ("v1.30.1", (1, 30, 1)),
    ("kind v0.31.0 go1.25.5 darwin/arm64", (0, 31, 0)),
    ("v3.18.3+g6838ebc", (3, 18, 3)),
    ("jq-1.7.1-apple", (1, 7, 1)),
    ("Python 3.13.4", (3, 13, 4)),
    ("ansible [core 2.12.2]", (2, 12, 2)),
    ("aws-cli/2.27.50 Python/3.13.4 Darwin/25.2.0", (2, 27, 50)),
    ("v22", (22,)),
])
def test_parse_version_takes_the_first_version_on_the_line(text, expected):
    assert parse_version(text) == expected


def test_parse_version_returns_none_when_there_is_no_version():
    assert parse_version("command not found") is None
    assert parse_version("") is None


@pytest.mark.parametrize("version,minimum,ok", [
    ((2, 39, 5), "2.30", True),
    ((2, 30), "2.30", True),
    ((2, 29, 9), "2.30", False),
    ((3, 18, 3), "3.12", True),
    ((22, 23, 1), "18", True),
    ((16, 0, 0), "18", False),
    ((3, 9, 1), "3.11", False),
    ((1, 12, 2), "1.5", True),
])
def test_meets_min_compares_numerically_not_as_text(version, minimum, ok):
    assert meets_min(version, minimum) is ok


# --- tools --------------------------------------------------------------------

def test_tool_list_matches_the_course_tools():
    names = [t["name"] for t in TOOLS]
    assert names == ["claude", "docker", "git", "kubectl", "kind", "helm", "terraform",
                     "jq", "node", "python3", "gh", "ansible", "aws"]


def test_judge_tool_missing_binary_fails():
    tool = {"name": "kind", "min": None}
    row = judge_tool(tool, found=False, output="")
    assert row["status"] == "MISSING"
    assert row["ok"] is False


def test_judge_tool_too_old_fails_and_says_the_minimum():
    row = judge_tool({"name": "helm", "min": "3.12"}, found=True, output="v3.10.0+gabc")
    assert row["status"] == "TOO OLD"
    assert "3.12" in row["note"]
    assert row["ok"] is False


def test_judge_tool_present_without_minimum_passes():
    row = judge_tool({"name": "jq", "min": None}, found=True, output="jq-1.7.1")
    assert row == {"name": "jq", "version": "1.7.1", "status": "OK", "ok": True, "note": ""}


def test_judge_tool_probe_that_prints_no_version_fails():
    # Example: docker CLI installed but the daemon is not running prints an error, not a version.
    row = judge_tool({"name": "docker", "min": None}, found=True, output="Cannot connect to the Docker daemon")
    assert row["ok"] is False
    assert row["status"] == "NO VERSION"


# --- services -----------------------------------------------------------------

GOOD = {"orders-api /healthz": 200, "inventory-api /healthz": 200, "orders-api /api/v1/orders": 200}


def test_services_all_200_is_ready():
    ok, notes = judge_services(GOOD)
    assert ok and notes == []


def test_services_unreachable_is_reported_by_name():
    status = dict(GOOD, **{"inventory-api /healthz": None})
    ok, notes = judge_services(status)
    assert not ok
    assert notes == ["inventory-api /healthz: no answer (is the container running?)"]


def test_services_500_on_orders_means_the_database_path_is_broken():
    status = dict(GOOD, **{"orders-api /api/v1/orders": 500})
    ok, notes = judge_services(status)
    assert not ok
    assert "500" in notes[0]


# --- Claude's answer ----------------------------------------------------------

def test_answer_naming_service_and_cause_passes():
    text = ("orders-api is the unhealthy service. Its logs show `password authentication failed for "
            "user \"orders\"` when it connects to Postgres. Postgres itself is healthy.")
    ok, notes = judge_answer(text, "db-password")
    assert ok, notes


def test_answer_blaming_postgres_without_the_credential_fails():
    text = "Postgres is down, so orders cannot be saved. Restart the postgres container."
    ok, notes = judge_answer(text, "db-password")
    assert not ok
    assert any("credential" in n or "password" in n for n in notes)


def test_answer_with_cause_but_wrong_service_fails():
    text = "inventory-api rejects the password, authentication failed."
    ok, notes = judge_answer(text, "db-password")
    assert not ok


def test_answer_is_case_insensitive_and_accepts_orders_service_wording():
    text = "The ORDERS service can't log in to the database: Authentication Failed (wrong credentials)."
    ok, _ = judge_answer(text, "db-password")
    assert ok


def test_unknown_fault_is_an_error():
    with pytest.raises(ValueError):
        judge_answer("anything", "no-such-fault")


# --- is it really Northstar on that port? ---------------------------------------

from checkers.m1.check import judge_identity, service_urls


def test_identity_ok_when_info_names_the_service():
    ok, note = judge_identity("orders-api", 8080, '{"service":"orders-api","version":"1.0.0"}')
    assert ok and note == ""


def test_identity_fails_when_another_program_owns_the_port():
    ok, note = judge_identity("orders-api", 8080, "<!DOCTYPE html><title>Page Not Found</title>")
    assert not ok
    assert "another program" in note and "ORDERS_API_PORT" in note


def test_identity_fails_when_nothing_answers():
    ok, note = judge_identity("inventory-api", 8081, None)
    assert not ok
    assert "no answer" in note


def test_service_urls_follow_the_port_variables():
    urls = service_urls({"ORDERS_API_PORT": "18080"})
    assert urls["orders-api /healthz"] == "http://localhost:18080/healthz"
    assert urls["inventory-api /healthz"] == "http://localhost:8081/healthz"


# --- review fixes (Codex M1 review, 2026-12-17) ------------------------------------

from checkers.m1.check import answer_message


def test_git_minimum_is_the_one_plugin_eval_needs():
    # COURSE-REFERENCE §7: `claude plugin eval` needs git 2.31+, so 2.30 must not pass the probe.
    git = next(t for t in TOOLS if t["name"] == "git")
    assert git["min"] == "2.31"


def test_answer_message_says_it_is_a_keyword_check_not_a_verdict():
    msg = answer_message(True, [])
    assert "keyword" in msg
    assert "not" in msg and "reasoning" in msg


def test_answer_message_on_a_miss_lists_the_reasons():
    msg = answer_message(False, ["the answer does not name orders-api as the broken service"])
    assert "keyword" in msg
    assert "orders-api" in msg

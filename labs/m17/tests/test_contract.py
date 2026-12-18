"""Offline tests for the operating contract: one TOML file per agent, validated against contract.schema.json."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
import contract  # noqa: E402

GOOD = """
agent = "investigator"
owner = "Kabir, platform engineer"
level = "L1"
job = "Investigate an incident from evidence files; name the change or say inconclusive."

[limits]
model = "sonnet"
tools = ["Read", "Grep", "Glob"]
writes = "none"
max_budget_usd_per_run = 0.50
max_runs_per_day = 20

[kill_switch]
how = "a file named STOP in the exam workspace; exam.py refuses every live run while it is there"
last_drill = "2026-12-18"
drill_evidence = "runs/drills/kill-switch.json"

[exam]
min_cases = 9
rerun_on = ["model change", "Claude Code upgrade", "prompt or skill change", "new hard case"]

[next_level]
level = "L2"
may = "write a fix on a branch for a person to review"
min_score = 0.9
max_critical_failures = 0
min_live_cases = 3
max_cost_per_case_usd = 0.20
"""


def write(tmp_path, text, name="investigator.toml"):
    p = tmp_path / name
    p.write_text(text)
    return p


def test_a_complete_contract_validates(tmp_path):
    assert contract.validate_file(write(tmp_path, GOOD)) == []


@pytest.mark.parametrize("cut", ["owner", "level", "[kill_switch]", "[next_level]", "max_budget_usd_per_run"])
def test_a_missing_part_is_named(tmp_path, cut):
    lines = GOOD.splitlines()
    if cut.startswith("["):
        i = lines.index(cut)
        j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("[")), len(lines))
        lines = lines[:i] + lines[j:]
    else:
        lines = [l for l in lines if not l.startswith(cut + " ")]
    errors = contract.validate_file(write(tmp_path, "\n".join(lines)))
    assert errors and any(cut.strip("[]") in e for e in errors), errors


def test_levels_and_values_are_checked(tmp_path):
    bad = GOOD.replace('level = "L1"', 'level = "L7"')
    assert any("level" in e for e in contract.validate_file(write(tmp_path, bad)))
    # the next level must be above the current one
    bad = GOOD.replace('level = "L2"', 'level = "L1"')
    assert any("next_level.level" in e for e in contract.validate_file(write(tmp_path, bad)))
    bad = GOOD.replace("min_score = 0.9", "min_score = 1.5")
    assert any("min_score" in e for e in contract.validate_file(write(tmp_path, bad)))
    bad = GOOD.replace('last_drill = "2026-12-18"', 'last_drill = "soon"')
    assert any("last_drill" in e for e in contract.validate_file(write(tmp_path, bad)))


def test_an_owner_must_be_a_person_not_blank_or_tbd(tmp_path):
    for owner in ['""', '"TBD"', '"the team"']:
        bad = GOOD.replace('owner = "Kabir, platform engineer"', f"owner = {owner}")
        assert any("owner" in e for e in contract.validate_file(write(tmp_path, bad))), owner


def test_unknown_keys_are_refused(tmp_path):
    bad = GOOD.replace("[limits]", "[limits]\nunlimited = true")
    assert any("unlimited" in e for e in contract.validate_file(write(tmp_path, bad)))


def test_broken_toml_is_an_error_not_a_crash(tmp_path):
    assert contract.validate_file(write(tmp_path, "agent = ")) != []


def test_never_drilled_is_allowed_but_reported(tmp_path):
    p = write(tmp_path, GOOD.replace('last_drill = "2026-12-18"', 'last_drill = "never"'))
    assert contract.validate_file(p) == []
    assert contract.load(p)["kill_switch"]["last_drill"] == "never"

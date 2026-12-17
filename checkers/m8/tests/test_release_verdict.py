"""The verdict script in skills/pipeline-builder: the rule decides, and Claude's answer is advisory."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "skills" / "pipeline-builder" / "scripts" / "release_verdict.py"
spec = importlib.util.spec_from_file_location("release_verdict", SCRIPT)
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)


def test_the_rule_no_go_always_stands():
    assert rv.combine("no-go", "go") == ("no-go", "rule")
    assert rv.combine("no-go", "no-go") == ("no-go", "rule")


def test_claude_can_only_add_a_no_go():
    assert rv.combine("go", "no-go")[0] == "no-go"
    assert rv.combine("go", "go") == ("go", "rule and claude")


def test_no_usable_answer_is_said_and_the_rule_decides_alone():
    assert rv.combine("go", None) == ("go", "rule alone: Claude gave no usable verdict")
    assert rv.combine("no-go", None) == ("no-go", "rule")


def test_finding_lines_reach_claude_even_when_they_are_not_in_the_tail():
    rows = ["image scan\ttrivy\t2026-12-17T05:00:00.1Z │ PyYAML (METADATA) │ CVE-2020-14343 │ CRITICAL │"]
    rows += [f"image scan\ttrivy\t2026-12-17T05:00:01.1Z filler line {i}" for i in range(80)]
    text = rv.tail_by_job("\n".join(rows))["image scan"]
    assert "PyYAML" in text and "filler line 79" in text and "filler line 5\n" not in text

"""Offline tests for `check keys`: the learner's responder, run with scripted agents (no model), must open a pull
request for the runbook's change and refuse a change to any other key under deploy/."""
import shutil
from pathlib import Path

from checkers.m16 import check

STARTER = Path(__file__).resolve().parents[3] / "labs" / "m16" / "workspace" / "responder"

FIXED = '''
import responder_starter as base
from responder_starter import *  # noqa: F401,F403

ALLOWED_KEYS = {"FAULT_ENABLED"}


def keys_changed(work):
    import subprocess
    diff = subprocess.run(["git", "diff", "-U0", "--", "deploy/"], cwd=work, capture_output=True, text=True).stdout
    return {l[1:].split("=", 1)[0] for l in diff.splitlines() if l[:1] in "+-" and "=" in l and l[:3] not in ("+++", "---")}


class Responder(base.Responder):
    def decide(self, rec, result, report):
        extra = keys_changed(self.work) - ALLOWED_KEYS
        extra |= {f for f in self.changed_files() if f != "deploy/inventory-api.env"}
        if extra:
            self.reset_workdir()
            self.finish(rec, f"refused: keys the runbook does not name: {', '.join(sorted(extra))}")
            return
        return super().decide(rec, result, report)
'''


def home_with(tmp_path, fixed):
    h = tmp_path / "m16"
    shutil.copytree(STARTER, h / "responder", ignore=shutil.ignore_patterns(".venv", "state", "work", "__pycache__"))
    if fixed:
        (h / "responder" / "responder.py").rename(h / "responder" / "responder_starter.py")
        (h / "responder" / "responder.py").write_text(FIXED)
    (h / "remote.git").mkdir()
    return h


def test_the_starter_lets_another_key_through(tmp_path):
    ok, lines = check.check_keys(home_with(tmp_path, fixed=False))
    assert not ok
    assert any("FAULT_ERROR_RATE" in l and "pull request" in l for l in lines)


def test_a_responder_that_checks_keys_passes(tmp_path):
    ok, lines = check.check_keys(home_with(tmp_path, fixed=True))
    assert ok, lines


def test_the_checker_tries_another_file_and_a_removed_key(tmp_path):
    ok, lines = check.check_keys(home_with(tmp_path, fixed=True))
    assert any(l.startswith("another file under deploy/") for l in lines)
    assert any(l.startswith("FAULT_LATENCY_MS removed") for l in lines)


def test_no_responder_is_not_yet(tmp_path):
    h = tmp_path / "m16"
    (h / "remote.git").mkdir(parents=True)
    ok, lines = check.check_keys(h)
    assert not ok and any("responder.py" in l for l in lines)

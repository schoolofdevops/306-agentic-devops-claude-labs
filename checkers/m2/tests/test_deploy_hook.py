"""Offline tests for the M2 deploy hook (.claude/hooks/no-agent-deploy.py).

The hook is a PreToolUse hook on Bash. Claude Code sends the event as JSON on stdin. The hook must deny a command
that RUNS labs/m2/deploy.sh, and allow every command that only reads or mentions it. No Docker, no Claude.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / ".claude" / "hooks" / "no-agent-deploy.py"


def run_hook(command, tool="Bash"):
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, text=True)
    return p


def decision(p):
    if not p.stdout.strip():
        return None
    return json.loads(p.stdout)["hookSpecificOutput"]


DENY = [
    "labs/m2/deploy.sh",
    "./labs/m2/deploy.sh",
    "bash labs/m2/deploy.sh",
    "sh ./labs/m2/deploy.sh",
    "/Users/x/agentic-ops-lab/labs/m2/deploy.sh",
    "ORDERS_API_PORT=28080 labs/m2/deploy.sh",
    "cd labs/m2 && ./deploy.sh",
    "docker compose ps && labs/m2/deploy.sh",
    "labs/m2/deploy.sh | tail -5",
    "bash -c 'labs/m2/deploy.sh'",
    "env DEPLOY_WAIT=5 bash labs/m2/deploy.sh",
    "source labs/m2/deploy.sh",
    "time labs/m2/deploy.sh",
]

ALLOW = [
    "cat labs/m2/deploy.sh",
    "head -20 labs/m2/deploy.sh",
    "grep -n readyz labs/m2/deploy.sh",
    "rg deploy labs/m2",
    "bash -n labs/m2/deploy.sh",
    "ls labs/m2",
    "git diff app/orders-api/src/health.py",
    "docker compose ps",
    "curl -s localhost:8080/readyz",
    "cat helm/templates/deployment.yaml",
    "echo labs/m2/deploy.sh",
    "python3 -m checkers.m2.check deploy",
    "git log --oneline -- labs/m2/deploy.sh",
]


@pytest.mark.parametrize("command", DENY)
def test_running_the_deploy_is_denied(command):
    p = run_hook(command)
    d = decision(p)
    assert p.returncode == 0
    assert d and d["permissionDecision"] == "deny", command


@pytest.mark.parametrize("command", ALLOW)
def test_reading_the_deploy_is_allowed(command):
    p = run_hook(command)
    assert p.returncode == 0
    assert decision(p) is None, command


def test_message_says_a_person_deploys():
    d = decision(run_hook("labs/m2/deploy.sh"))
    reason = d["permissionDecisionReason"]
    assert d["hookEventName"] == "PreToolUse"
    assert "person" in reason and "deploy" in reason
    assert "labs/m2/deploy.sh" in reason


def test_other_tools_are_ignored():
    event = {"tool_name": "Read", "tool_input": {"file_path": "labs/m2/deploy.sh"}}
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.strip() == ""


def test_garbage_input_does_not_block():
    p = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.strip() == ""


def test_hook_is_wired_in_settings():
    settings = json.loads((HOOK.parents[2] / ".claude" / "settings.json").read_text())
    cmds = [h["command"] for g in settings["hooks"]["PreToolUse"] if g["matcher"] == "Bash" for h in g["hooks"]]
    assert any(c.endswith(".claude/hooks/no-agent-deploy.py") for c in cmds)

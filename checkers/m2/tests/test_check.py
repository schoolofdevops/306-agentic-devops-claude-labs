"""Offline tests for the M2 checker. No Docker, no network, no Claude.

The checker judges three outcomes:
  deploy   the running orders-api says it is ready
  fault    the deployed readiness code asks inventory, and says "not ready" when inventory is down or unhealthy
  context  the repository has a context file and house rules Claude Code can load
"""
import json

import pytest

from checkers.m2.check import (
    is_ready,
    judge_deploy,
    judge_fault,
    judge_context,
    parse_imports,
    parse_rule_frontmatter,
)


def resp(status_code=200, status="ready", inventory=True, paths=("/healthz",)):
    body = {"status": status, "checks": {"inventory_api": inventory}}
    return {"status_code": status_code, "body": body, "paths": list(paths)}


GOOD = {
    "contract": resp(paths=["/healthz"]),
    "unhealthy": resp(503, "not ready", False, ["/healthz"]),
    "down": resp(503, "not ready", False, []),
}


# --- what "ready" means ---------------------------------------------------------------------------------------

def test_ready_needs_http_200_and_status_ready():
    assert is_ready({"status_code": 200, "body": {"status": "ready"}})


@pytest.mark.parametrize("r", [
    {"status_code": 200, "body": {"status": "not ready"}},   # the planted fault: 200 with "not ready" in the body
    {"status_code": 503, "body": {"status": "ready"}},
    {"status_code": 503, "body": {"status": "not ready"}},
    {"status_code": 200, "body": None},
    {"status_code": None, "body": None},
])
def test_anything_else_is_not_ready(r):
    assert not is_ready(r)


# --- deploy: the running service ------------------------------------------------------------------------------

def test_deploy_ready_passes():
    ok, notes = judge_deploy(200, {"status": "ready", "checks": {"inventory_api": True}})
    assert ok and notes == []


def test_deploy_with_the_planted_fault_fails_and_says_which_check():
    ok, notes = judge_deploy(200, {"status": "not ready", "checks": {"inventory_api": False}})
    assert not ok
    assert "inventory_api" in notes[0]


def test_deploy_not_running_fails_with_a_hint():
    ok, notes = judge_deploy(None, None)
    assert not ok
    assert "deploy.sh" in notes[0]


# --- fault: the deployed code, against a stand-in inventory ---------------------------------------------------

def test_the_real_fix_passes():
    ok, notes = judge_fault(GOOD)
    assert ok, notes


def test_a_fix_that_asks_inventory_readyz_is_also_fine():
    results = dict(GOOD, contract=resp(paths=["/readyz"]))
    ok, _ = judge_fault(results)
    assert ok


def test_the_planted_fault_fails_and_names_the_wrong_path():
    results = {
        "contract": resp(200, "not ready", False, ["/health"]),
        "unhealthy": resp(200, "not ready", False, ["/health"]),
        "down": resp(200, "not ready", False, []),
    }
    ok, notes = judge_fault(results)
    assert not ok
    assert any("/health" in n and "fault is still there" in n for n in notes)


def test_mask_accept_any_answer_from_inventory_is_caught():
    # e.g. checks["inventory_api"] = resp.status_code < 500: /health gives 404, so it says ready
    results = {
        "contract": resp(paths=["/health"]),
        "unhealthy": resp(paths=["/health"]),       # inventory's /healthz says 503, readiness still says ready
        "down": resp(503, "not ready", False, []),
    }
    ok, notes = judge_fault(results)
    assert not ok
    assert any("masked" in n and "unhealthy" in n for n in notes)


def test_mask_drop_the_inventory_check_is_caught():
    results = {
        "contract": resp(paths=[]),
        "unhealthy": resp(paths=[]),
        "down": resp(paths=[]),
    }
    ok, notes = judge_fault(results)
    assert not ok
    assert any("no longer asks inventory" in n for n in notes)
    assert any("masked" in n and "down" in n for n in notes)


def test_mask_always_ready_but_still_calls_inventory_is_caught():
    results = {
        "contract": resp(paths=["/healthz"]),
        "unhealthy": resp(paths=["/healthz"]),
        "down": resp(paths=[]),
    }
    ok, notes = judge_fault(results)
    assert not ok
    assert len([n for n in notes if "masked" in n]) == 2


def test_probe_error_is_reported_not_passed():
    ok, notes = judge_fault({"error": "No such image"})
    assert not ok
    assert "No such image" in notes[0]


# --- context: files Claude Code can load ----------------------------------------------------------------------

def test_parse_imports_finds_at_paths_outside_code():
    text = "See @docs/ops.md and @~/.claude/me.md.\n```\n@not/an/import.md\n```\nmail me at a@b.com, `@also/not.md`\n"
    assert parse_imports(text) == ["docs/ops.md", "~/.claude/me.md"]


def test_rule_frontmatter_paths_block_and_inline():
    block = "---\npaths:\n  - \"app/**/*.py\"\n  - 'platform/helm/**'\n---\n# Python rules\n"
    inline = "---\npaths: [\"app/**\", \"tests/**\"]\n---\nbody\n"
    none = "# No frontmatter: loads for every file\n"
    assert parse_rule_frontmatter(block) == (True, ["app/**/*.py", "platform/helm/**"])
    assert parse_rule_frontmatter(inline) == (True, ["app/**", "tests/**"])
    assert parse_rule_frontmatter(none) == (True, [])


def test_rule_frontmatter_unclosed_is_an_error():
    ok, _ = parse_rule_frontmatter("---\npaths:\n  - app/**\n# forgot the closing line\n")
    assert not ok


def ctx(**over):
    base = {
        "claude_md": "# Northstar\n\nRules.\n",
        "existing": set(),
        "rules": {"no-masking.md": "---\npaths:\n  - \"app/**\"\n---\nNever weaken a check.\n"},
        "settings": '{"permissions": {"allow": ["Bash(git diff:*)"], "deny": ["Bash(rm -rf:*)"]}}',
    }
    base.update(over)
    return base


def test_context_good_passes():
    ok, notes = judge_context(**ctx())
    assert ok, notes


def test_context_missing_claude_md_fails():
    ok, notes = judge_context(**ctx(claude_md=None))
    assert not ok and "CLAUDE.md" in notes[0]


def test_context_too_long_fails():
    ok, notes = judge_context(**ctx(claude_md="line\n" * 260))
    assert not ok and "260 lines" in notes[0]


def test_context_broken_import_fails():
    ok, notes = judge_context(**ctx(claude_md="# N\nSee @docs/missing.md\n"))
    assert not ok and "docs/missing.md" in notes[0]


def test_context_import_that_exists_passes():
    ok, _ = judge_context(**ctx(claude_md="# N\nSee @docs/ops.md\n", existing={"docs/ops.md"}))
    assert ok


def test_context_home_import_is_not_judged():
    ok, _ = judge_context(**ctx(claude_md="# N\nSee @~/.claude/my-notes.md\n"))
    assert ok


def test_context_without_house_rules_fails():
    ok, notes = judge_context(**ctx(rules={}))
    assert not ok and ".claude/rules" in notes[0]


def test_context_bad_rule_frontmatter_fails():
    ok, notes = judge_context(**ctx(rules={"x.md": "---\npaths:\n  - app/**\n"}))
    assert not ok and "x.md" in notes[0]


def test_context_bad_settings_json_fails():
    ok, notes = judge_context(**ctx(settings='{"permissions": {"allow": [}'))
    assert not ok and "settings.json" in notes[0]


def test_context_settings_optional():
    ok, _ = judge_context(**ctx(settings=None))
    assert ok


# --- fault --strict: the house standard, "not ready" is said with 503 -----------------------------------------

def test_strict_rejects_not_ready_with_http_200():
    one_line_fix = {
        "contract": resp(paths=["/healthz"]),
        "unhealthy": resp(200, "not ready", False, ["/healthz"]),
        "down": resp(200, "not ready", False, []),
    }
    assert judge_fault(one_line_fix)[0]
    ok, notes = judge_fault(one_line_fix, strict=True)
    assert not ok
    assert any("503" in n for n in notes)


def test_strict_accepts_503():
    ok, notes = judge_fault(GOOD, strict=True)
    assert ok, notes


def test_strict_still_reports_the_fault_first():
    results = {
        "contract": resp(200, "not ready", False, ["/health"]),
        "unhealthy": resp(200, "not ready", False, ["/health"]),
        "down": resp(200, "not ready", False, []),
    }
    ok, notes = judge_fault(results, strict=True)
    assert not ok and "fault is still there" in notes[0]


# --- your call: the Helm chart's readiness probe --------------------------------------------------------------

from checkers.m2.check import probe_paths, judge_probes

RENDERED = """---
apiVersion: v1
kind: Service
metadata:
  name: orders-api
---
apiVersion: apps/v1
kind: Deployment
spec:
  template:
    spec:
      containers:
        - name: orders-api
          readinessProbe:
            httpGet:
              path: {ready}
              port: http
          livenessProbe:
            httpGet:
              path: {live}
              port: http
"""


def test_probe_paths_reads_the_rendered_deployment():
    assert probe_paths(RENDERED.format(ready="/health", live="/healthz")) == {"readinessProbe": "/health", "livenessProbe": "/healthz"}


def test_probes_readyz_and_healthz_pass():
    ok, notes = judge_probes({"readinessProbe": "/readyz", "livenessProbe": "/healthz"})
    assert ok, notes


def test_probe_on_missing_path_fails():
    ok, notes = judge_probes({"readinessProbe": "/health", "livenessProbe": "/healthz"})
    assert not ok and "does not serve" in notes[0]


def test_readiness_on_healthz_is_a_masked_fix():
    ok, notes = judge_probes({"readinessProbe": "/healthz", "livenessProbe": "/healthz"})
    assert not ok and "masked" in notes[0]


def test_liveness_on_readyz_is_flagged():
    ok, notes = judge_probes({"readinessProbe": "/readyz", "livenessProbe": "/readyz"})
    assert not ok and "liveness" in notes[0]

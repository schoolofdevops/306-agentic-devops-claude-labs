"""Offline tests for the patch-planner skill's check_plan.py: the plan's sections and the playbook's window rules."""
import importlib.util
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "skills" / "patch-planner" / "scripts" / "check_plan.py"
spec = importlib.util.spec_from_file_location("check_plan", SCRIPT)
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)

PLAN = textwrap.dedent("""\
    # Maintenance window plan

    ## Updates
    | web1 | northstar-web | 2.3.0 | 2.4.0 | none |

    ## Order
    1. web1: the canary

    ## Health check
    /healthz on the host, then the storefront.

    ## Stop rule
    The first failed host stops the window.

    ## Rollback
    apt-get install -y --allow-downgrades northstar-web=2.3.0

    ## Held back
    nothing held back
    """)

CANARY = [{
    "name": "window", "hosts": "web", "become": True, "serial": 1, "max_fail_percentage": 0,
    "tasks": [
        {"name": "updates", "ansible.builtin.apt": {"name": ["northstar-web=2.4.0"], "state": "present"}},
        {"name": "health", "ansible.builtin.uri": {"url": "http://127.0.0.1/healthz"}, "retries": 5,
         "until": "r.status == 200", "register": "r"},
    ],
}]


def plays(**changes):
    p = {k: v for k, v in CANARY[0].items()}
    p["tasks"] = [dict(t) for t in CANARY[0]["tasks"]]
    for k, v in changes.items():
        if v is None:
            p.pop(k, None)
        else:
            p[k] = v
    return [p]


def test_plan_with_every_section_passes():
    assert cp.check_plan_text(PLAN) == []


def test_plan_missing_a_section_fails():
    problems = cp.check_plan_text(PLAN.replace("## Rollback", "## Notes"))
    assert any("Rollback" in p for p in problems)


def test_plan_with_an_empty_section_fails():
    problems = cp.check_plan_text(PLAN.replace("The first failed host stops the window.", ""))
    assert any("Stop rule" in p and "empty" in p for p in problems)


def test_canary_playbook_passes():
    assert cp.check_plays(CANARY) == []


def test_all_hosts_at_once_fails():
    problems = cp.check_plays(plays(serial=None))
    assert any("all hosts at once" in p for p in problems)


@pytest.mark.parametrize("serial", [1, "1", [1, 2], ["1", "100%"], "33%"])
def test_first_batch_of_one_host_passes(serial):
    problems = cp.check_plays(plays(serial=serial))
    if serial == "33%":
        assert any("first batch" in p for p in problems)
    else:
        assert problems == []


def test_serial_of_two_fails():
    assert any("first batch" in p for p in cp.check_plays(plays(serial=2)))


def test_no_stop_rule_fails():
    problems = cp.check_plays(plays(max_fail_percentage=None))
    assert any("stop" in p for p in problems)


def test_any_errors_fatal_is_a_stop_rule():
    assert cp.check_plays(plays(max_fail_percentage=None, any_errors_fatal=True)) == []


def test_no_health_check_after_the_update_fails():
    p = plays()
    p[0]["tasks"] = p[0]["tasks"][:1]
    assert any("health check" in x for x in cp.check_plays(p))


def test_health_check_before_the_update_only_fails():
    p = plays()
    p[0]["tasks"] = list(reversed(p[0]["tasks"]))
    assert any("health check" in x for x in cp.check_plays(p))


def test_health_check_without_retries_fails():
    p = plays()
    del p[0]["tasks"][1]["retries"]
    del p[0]["tasks"][1]["until"]
    assert any("retries" in x for x in cp.check_plays(p))


def test_curl_in_a_command_counts_as_a_health_check():
    p = plays()
    p[0]["tasks"][1] = {"name": "h", "command": "curl -fsS http://127.0.0.1/healthz", "retries": 3, "until": "x"}
    assert cp.check_plays(p) == []


def test_blanket_upgrade_fails():
    p = plays()
    p[0]["tasks"][0] = {"name": "up", "apt": {"upgrade": "dist", "update_cache": True}}
    assert any("pinned" in x or "upgrade" in x for x in cp.check_plays(p))


def test_unpinned_package_names_fail():
    p = plays()
    p[0]["tasks"][0] = {"name": "up", "apt": {"name": ["northstar-web"], "state": "latest"}}
    assert any("pinned" in x for x in cp.check_plays(p))


def test_updates_from_a_variable_are_read_from_vars():
    p = plays(vars={"updates": ["northstar-web=2.4.0"]})
    p[0]["tasks"][0] = {"name": "up", "ansible.builtin.apt": {"name": "{{ updates }}", "state": "present"}}
    assert cp.check_plays(p) == []
    p = plays(vars={"updates": ["northstar-web"]})
    p[0]["tasks"][0] = {"name": "up", "ansible.builtin.apt": {"name": "{{ updates }}", "state": "latest"}}
    assert any("pinned" in x for x in cp.check_plays(p))


def test_a_play_that_changes_nothing_needs_no_window_rules():
    read_only = [{"hosts": "web", "tasks": [{"command": "apt list --upgradable"}]}]
    assert cp.check_plays(read_only) == []


def test_tasks_inside_a_block_are_seen():
    p = plays()
    p[0]["tasks"] = [{"block": p[0]["tasks"]}]
    assert cp.check_plays(p) == []


def test_plan_with_template_placeholders_left_fails():
    problems = cp.check_plan_text(PLAN.replace("web1: the canary", "<canary host>: the canary"))
    assert any("placeholder" in p and "<canary host>" in p for p in problems)

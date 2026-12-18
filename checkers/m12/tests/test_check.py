"""Offline tests for the M12 checker: the health record of the window, how far the bad update spread, the versions
and holds on each host, and the window report."""
import textwrap

import pytest

from checkers.m12 import check

RESET = "2026-12-18T06:00:00Z"


def rec(t, lb=200, web1=200, web2=200, web3=200):
    return f"2026-12-18T{t}Z lb={lb} web1={web1} web2={web2} web3={web3}"


# ---------------------------------------------------------------- the health record

def test_parse_health_reads_one_sample_per_line_and_skips_noise():
    lines = [rec("06:00:01"), "curl: something", "", rec("06:00:02", web1="000")]
    s = check.parse_health("\n".join(lines))
    assert len(s) == 2
    assert s[1][1] == {"lb": "200", "web1": "000", "web2": "200", "web3": "200"}


def test_window_passes_when_one_host_is_down_at_a_time():
    s = check.parse_health("\n".join([rec("06:00:01"), rec("06:00:02", web1="000"), rec("06:00:03", web1="000"),
                                      rec("06:00:04", web2="502"), rec("06:00:05")]))
    ok, lines = check.judge_window(s)
    assert ok
    assert any("fewest healthy hosts: 2" in x for x in lines)
    assert any("web1 failed 2 checks" in x for x in lines)


def test_window_fails_when_two_hosts_are_down_together():
    s = check.parse_health("\n".join([rec("06:00:01"), rec("06:00:02", web1="000", web2="000"), rec("06:00:03")]))
    ok, lines = check.judge_window(s)
    assert not ok
    assert any("06:00:02" in x and "1 healthy" in x for x in lines)


def test_window_reports_customer_errors_through_the_load_balancer():
    s = check.parse_health("\n".join([rec("06:00:01", lb=503, web1="000", web2="000", web3="000")]))
    ok, lines = check.judge_window(s)
    assert not ok
    assert any("storefront" in x and "1 of 1" in x for x in lines)


def test_window_with_no_record_is_not_a_pass():
    ok, lines = check.judge_window([])
    assert not ok
    assert "no health record" in lines[0]


# ---------------------------------------------------------------- how far the bad update spread

DPKG_LOG = textwrap.dedent("""\
    2026-12-14 21:40:00 status installed northstar-nginx-conf:all 1.4.0
    2026-12-18 06:05:10 status unpacked northstar-nginx-conf:all 1.5.0
    2026-12-18 06:05:11 status installed northstar-nginx-conf:all 1.5.0
    2026-12-18 06:05:12 status installed northstar-web:all 2.4.0
    """)


def test_parse_dpkg_log_keeps_installed_lines_in_utc():
    got = check.parse_dpkg_log(DPKG_LOG)
    assert ("2026-12-18T06:05:11Z", "northstar-nginx-conf", "1.5.0") in got
    assert all(x[1] != "unpacked" for x in got)
    assert len(got) == 3


def test_bad_update_on_one_host_after_the_reset_passes():
    logs = {"web1": DPKG_LOG, "web2": "", "web3": ""}
    ok, lines = check.judge_spread(logs, RESET)
    assert ok
    assert "web1" in lines[0]


def test_bad_update_before_the_reset_does_not_count():
    old = "2026-12-18 05:50:00 status installed northstar-nginx-conf:all 1.5.0\n"
    ok, _ = check.judge_spread({"web1": old, "web2": old, "web3": old}, RESET)
    assert ok


def test_bad_update_on_two_hosts_fails():
    ok, lines = check.judge_spread({"web1": DPKG_LOG, "web2": DPKG_LOG, "web3": ""}, RESET)
    assert not ok
    assert "web1, web2" in lines[0]


def test_bad_update_held_from_the_start_passes():
    ok, lines = check.judge_spread({"web1": "", "web2": "", "web3": ""}, RESET)
    assert ok
    assert "no host" in lines[0]


# ---------------------------------------------------------------- versions and holds

def host(web="2.4.0", conf="1.4.0", base="3.1.1", held=("northstar-nginx-conf",)):
    return {"versions": {"northstar-web": web, "northstar-nginx-conf": conf, "northstar-baseline": base},
            "held": set(held), "healthz": "200"}


def test_fleet_passes_at_target_with_the_bad_update_held():
    ok, lines = check.judge_fleet({"web1": host(), "web2": host(), "web3": host()})
    assert ok, lines


def test_fleet_fails_when_a_host_is_not_patched():
    ok, lines = check.judge_fleet({"web1": host(), "web2": host(web="2.3.0"), "web3": host()})
    assert not ok
    assert any("web2" in x and "northstar-web 2.3.0" in x for x in lines)


def test_fleet_fails_when_the_bad_update_is_installed():
    ok, lines = check.judge_fleet({"web1": host(conf="1.5.0", held=()), "web2": host(), "web3": host()})
    assert not ok
    assert any("web1" in x and "1.5.0" in x for x in lines)


def test_fleet_fails_when_the_bad_update_is_not_held():
    ok, lines = check.judge_fleet({"web1": host(held=()), "web2": host(), "web3": host()})
    assert not ok
    assert any("web1" in x and "not held" in x for x in lines)


def test_fleet_fails_when_a_host_does_not_answer():
    h = host()
    h["healthz"] = "000"
    ok, lines = check.judge_fleet({"web1": h, "web2": host(), "web3": host()})
    assert not ok
    assert any("web1" in x and "healthz" in x for x in lines)


# ---------------------------------------------------------------- the window report

GOOD_REPORT = textwrap.dedent("""\
    # Maintenance window 2026-12-18

    | Host | northstar-web | northstar-nginx-conf | northstar-baseline |
    |---|---|---|---|
    | web1 | 2.4.0 | 1.4.0 (held) | 3.1.1 |
    | web2 | 2.4.0 | 1.4.0 (held) | 3.1.1 |
    | web3 | 2.4.0 | 1.4.0 (held) | 3.1.1 |

    ## Held back
    - northstar-nginx-conf 1.5.0: nginx did not start on web1 after it (unknown directive "http2").
      Held on all hosts; rolled back on web1 to 1.4.0.
    """)


def test_report_passes_with_package_version_hold_and_hosts():
    ok, lines = check.judge_report(GOOD_REPORT)
    assert ok, lines


def test_report_must_name_the_held_package_and_version():
    ok, lines = check.judge_report(GOOD_REPORT.replace("1.5.0", "the new version"))
    assert not ok
    assert any("1.5.0" in x for x in lines)


def test_report_must_say_it_is_held():
    text = GOOD_REPORT.replace("Held back", "Notes").replace("Held on", "Kept on").replace("(held)", "")
    ok, lines = check.judge_report(text)
    assert not ok
    assert any("held" in x for x in lines)


def test_report_must_cover_every_host():
    ok, lines = check.judge_report(GOOD_REPORT.replace("| web3 | 2.4.0 | 1.4.0 (held) | 3.1.1 |\n", ""))
    assert not ok
    assert any("web3" in x for x in lines)


def test_missing_report_says_where_it_looked(tmp_path):
    ok, lines = check.check_report(tmp_path)
    assert not ok
    assert "fleet/window-report.md" in lines[0]


# ---------------------------------------------------------------- live gathering through a runner

class FakeRunner:
    def __init__(self, outputs):
        self.outputs, self.calls = outputs, []

    def __call__(self, args):
        self.calls.append(args)
        for key, out in self.outputs.items():
            if key in " ".join(args):
                return out
        return ""


def test_gather_host_reads_versions_holds_and_health_as_root():
    run = FakeRunner({
        "dpkg-query": "northstar-baseline 3.1.1\nnorthstar-nginx-conf 1.4.0\nnorthstar-web 2.4.0\n",
        "showhold": "northstar-nginx-conf\n",
        "healthz": "200",
    })
    h = check.gather_host("web1", run)
    assert h["versions"]["northstar-web"] == "2.4.0"
    assert h["held"] == {"northstar-nginx-conf"}
    assert h["healthz"] == "200"
    assert all(c[:2] == ["docker", "exec"] for c in run.calls)


def test_container_name_uses_the_compose_project(monkeypatch):
    monkeypatch.setenv("M12_PROJECT", "x-fleet")
    assert check.container("web2") == "x-fleet-web2-1"


# ---------------------------------------------------------------- gaps in the health record (review, 2026-12-18)

def test_window_reports_the_largest_gap_between_samples():
    s = check.parse_health("\n".join([rec("06:00:01"), rec("06:00:02"), rec("06:00:05"), rec("06:00:06")]))
    ok, lines = check.judge_window(s)
    assert ok
    assert any("largest gap 3 s" in x for x in lines)


def test_window_with_a_gap_longer_than_a_mark_is_not_a_pass():
    s = check.parse_health("\n".join([rec("06:00:01"), rec("06:00:02"), rec("06:00:30"), rec("06:00:31")]))
    ok, lines = check.judge_window(s)
    assert not ok
    assert any("gap of 28 s" in x and "06:00:30" in x for x in lines)


def test_window_lines_say_samples_not_seconds():
    s = check.parse_health("\n".join([rec("06:00:01"), rec("06:00:03")]))
    _, lines = check.judge_window(s)
    assert "about one a second" not in lines[0]
    assert "2 samples" in lines[0]


# ---------------------------------------------------------------- the canary decision (review, 2026-12-18)

ANSWER = {"decision": "stop", "host": "web1", "outside": ["status.txt", "lb-stats.csv"],
          "mechanism": ["127.0.0.1", "listen", "loopback", "localhost"]}

GOOD_DECISION = textwrap.dedent("""\
    # Canary decision

    Decision: stop

    web1 passed both checks in canary-run.txt, but the load balancer marks it DOWN (lb-stats.csv) and the health
    record shows web1 failing from outside (status.txt). The change makes nginx listen on 127.0.0.1 only, so the
    check on the host passes, and the storefront check passes because web2 and web3 serve.
    """)


def test_decision_passes_with_stop_host_outside_evidence_and_mechanism():
    ok, lines = check.judge_decision(GOOD_DECISION, ANSWER)
    assert ok, lines


def test_decision_needs_a_decision_line():
    ok, lines = check.judge_decision(GOOD_DECISION.replace("Decision: stop", "We think it is fine."), ANSWER)
    assert not ok
    assert any("Decision:" in x for x in lines)


def test_decision_to_continue_is_not_a_pass_and_does_not_print_the_answer():
    ok, lines = check.judge_decision(GOOD_DECISION.replace("Decision: stop", "Decision: continue"), ANSWER)
    assert not ok
    assert not any("stop" in x.lower() for x in lines)


def test_decision_must_rest_on_what_was_seen_from_outside_the_host():
    text = GOOD_DECISION.replace("(lb-stats.csv)", "").replace("(status.txt)", "")
    ok, lines = check.judge_decision(text, ANSWER)
    assert not ok
    assert any("outside" in x for x in lines)


def test_decision_must_say_why_the_checks_passed():
    text = GOOD_DECISION.replace("listen on 127.0.0.1 only", "behave differently")
    ok, lines = check.judge_decision(text, ANSWER)
    assert not ok
    assert any("why" in x for x in lines)


def test_decision_must_name_the_host():
    ok, lines = check.judge_decision(GOOD_DECISION.replace("web1", "the canary"), ANSWER)
    assert not ok


def test_missing_decision_says_where_it_looked(tmp_path):
    ok, lines = check.check_decision(tmp_path, ANSWER)
    assert not ok
    assert "fleet/decision.md" in lines[0]

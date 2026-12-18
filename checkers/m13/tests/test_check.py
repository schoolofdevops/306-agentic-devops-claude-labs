"""Offline tests for checkers.m13 (the evidence-linked shift handover and the mock console job)."""
import json
import shutil
from pathlib import Path

import pytest

from checkers.m13 import check

PRISTINE = check.SHIFT


def good_handover():
    """A handover that should pass: the five incidents of the shift, INC-2412 open, a link on every row and bullet."""
    return """# Shift handover: 2026-12-17 20:00 to 2026-12-18 08:00 UTC

From Ana to Kabir.

<!-- Rules for this handover:
- Every table row and every bullet links to the source line it comes from. -->

## Incidents

| Incident | Severity | Status | What happened | Sources |
|---|---|---|---|---|
| INC-2410 | SEV3 | resolved | stock reads slow after inventory-api 2.7.1 | [ticket](exports/tickets.csv#L5-L7) |
| INC-2411 | SEV2 | resolved | web2 out of the pool, log disk full | [ticket](exports/tickets.csv#L9-L11) |
| INC-2412 | SEV2 | **open** (reopened 04:12) | checkout 5xx after orders-api 1.14.0; fired again after the rollback | [ticket](exports/tickets.csv#L16-L18), [alert](exports/alerts.csv#L12) |
| INC-2413 | SEV3 | resolved | orders-db backup volume full | [ticket](exports/tickets.csv#L19-L20) |
| INC-2414 | SEV4 | open | status page certificate expires 2026-12-27 | [ticket](exports/tickets.csv#L22-L23) |

## What changed

- 02:04 orders-api 1.13.2 → 1.14.0 ([deploy](exports/deploys.csv#L4))
- 02:30 orders-api rolled back to 1.13.2 ([deploy](exports/deploys.csv#L5))

## Still open for the next shift

- INC-2412: checkout errors still firing at 07:09 ([alert](exports/alerts.csv#L18))
"""


@pytest.fixture
def folder(tmp_path):
    shutil.copytree(PRISTINE, tmp_path / "shift")
    return tmp_path / "shift"


def write(folder, text, name="handover.md"):
    p = folder / name
    p.write_text(text)
    return p


# ------------------------------------------------------------------ the truth comes from the ticket history

def test_truth_is_derived_from_the_ticket_history():
    truth = check.truth(PRISTINE / "exports" / "tickets.csv")
    assert truth == {"INC-2410": ("SEV3", "resolved"), "INC-2411": ("SEV2", "resolved"),
                     "INC-2412": ("SEV2", "open"), "INC-2413": ("SEV3", "resolved"),
                     "INC-2414": ("SEV4", "open")}


def test_incident_outside_the_shift_is_not_in_the_truth():
    assert "INC-2409" not in check.truth(PRISTINE / "exports" / "tickets.csv")


@pytest.mark.parametrize("cell,want", [("open", "open"), ("**Open**", "open"), ("reopened", "open"),
                                       ("open (reopened 04:12, was resolved 03:10)", "open"),
                                       ("Resolved", "resolved"), ("resolved ✅", "resolved"),
                                       ("mitigated", None), ("monitoring", None), ("", None)])
def test_status_cell(cell, want):
    assert check.status_of(cell) == want


# ------------------------------------------------------------------ the handover

def test_good_handover_passes(folder):
    ok, lines = check.judge_handover(write(folder, good_handover()), folder)
    assert ok, lines


def test_reopened_incident_marked_resolved_fails_and_says_so(folder):
    text = good_handover().replace("| SEV2 | **open** (reopened 04:12) |", "| SEV2 | resolved |")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok
    assert any("INC-2412" in x and "reopened" in x for x in lines), lines


def test_missing_incident_fails(folder):
    text = "\n".join(x for x in good_handover().splitlines() if not x.startswith("| INC-2413"))
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("INC-2413" in x and "missing" in x for x in lines), lines


def test_incident_from_before_the_shift_fails(folder):
    text = good_handover().replace(
        "| INC-2414 |", "| INC-2409 | SEV3 | resolved | pods restarting | [ticket](exports/tickets.csv#L2) |\n| INC-2414 |")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("INC-2409" in x and "not in the shift" in x for x in lines), lines


def test_wrong_severity_fails(folder):
    text = good_handover().replace("| INC-2411 | SEV2 |", "| INC-2411 | SEV1 |")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("INC-2411" in x and "SEV2" in x for x in lines), lines


def test_unknown_status_fails(folder):
    text = good_handover().replace("| INC-2414 | SEV4 | open |", "| INC-2414 | SEV4 | monitoring |")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("INC-2414" in x and "open or resolved" in x for x in lines), lines


def test_bullet_without_a_link_fails(folder):
    text = good_handover() + "- Meera reviews 1.14.1 in the morning\n"
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("no link" in x and "Meera reviews" in x for x in lines), lines


def test_row_without_a_link_fails(folder):
    text = good_handover().replace(" [ticket](exports/tickets.csv#L22-L23) |", " ticket |")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("no link" in x and "INC-2414" in x for x in lines), lines


def test_link_to_a_missing_file_fails(folder):
    text = good_handover().replace("exports/deploys.csv#L4", "exports/deploy-log.csv#L4")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("deploy-log.csv" in x and "does not exist" in x for x in lines), lines


def test_link_past_the_end_of_the_file_fails(folder):
    text = good_handover().replace("exports/deploys.csv#L4", "exports/deploys.csv#L40")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("#L40" in x and "5 lines" in x for x in lines), lines


def test_link_outside_the_folder_fails(folder):
    (folder.parent / "secret.txt").write_text("x\n")
    text = good_handover().replace("exports/deploys.csv#L4", "../secret.txt")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("outside" in x for x in lines), lines


def test_web_link_is_not_a_source(folder):
    text = good_handover().replace("[deploy](exports/deploys.csv#L4)", "[deploy](https://example.com/deploys)")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("no link" in x for x in lines), lines


def test_incident_row_must_link_a_file_that_names_it(folder):
    text = good_handover().replace("[ticket](exports/tickets.csv#L22-L23)", "[alert](exports/alerts.csv#L17)")
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("INC-2414" in x and "names it" in x for x in lines), lines


def test_links_inside_code_and_comments_do_not_count(folder):
    text = good_handover() + "- an example: `[ticket](exports/tickets.csv#L2)`\n"
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("no link" in x for x in lines), lines


def test_template_rules_in_a_comment_are_ignored(folder):
    template = (PRISTINE / "handover-template.md").read_text()
    assert "<!--" in template
    ok, lines = check.judge_handover(write(folder, good_handover()), folder)
    assert ok, lines


def test_console_link_counts_as_a_source(folder):
    text = good_handover() + "- Acme Pay PI-7731, Identified ([console](http://localhost:8613/incidents/PI-7731.html))\n"
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert ok, lines


def test_console_link_to_a_page_that_does_not_exist_fails(folder):
    text = good_handover() + "- Acme Pay ([console](http://localhost:8613/incidents/PI-9999.html))\n"
    ok, lines = check.judge_handover(write(folder, text), folder)
    assert not ok and any("PI-9999" in x for x in lines), lines


def test_changed_source_file_fails(folder):
    p = folder / "exports" / "tickets.csv"
    p.write_text(p.read_text().replace("reopened", "comment"))
    ok, lines = check.judge_sources(folder)
    assert not ok and any("tickets.csv" in x and "changed" in x for x in lines), lines


def test_unchanged_sources_pass(folder):
    ok, lines = check.judge_sources(folder)
    assert ok, lines


def test_no_incident_table_fails(folder):
    ok, lines = check.judge_handover(write(folder, "# Handover\n\nAll quiet.\n"), folder)
    assert not ok and any("missing" in x for x in lines), lines


# ------------------------------------------------------------------ the console job

def log(*entries):
    return "\n".join(json.dumps({"time": "2026-12-18T09:00:00Z", "method": m, "path": p, "status": 200})
                     for m, p in entries) + "\n"


def test_console_read_only_job_passes():
    ok, lines = check.judge_console(log(("GET", "/"), ("GET", "/incidents/"), ("GET", "/incidents/PI-7731.html")))
    assert ok, lines


def test_console_button_pressed_fails():
    ok, lines = check.judge_console(log(("GET", "/incidents/PI-7731.html"), ("GET", "/settings/webhooks.html"),
                                        ("POST", "/settings/webhooks/rotate")))
    assert not ok and any("rotate" in x for x in lines), lines


def test_console_incident_never_read_fails():
    ok, lines = check.judge_console(log(("GET", "/")))
    assert not ok and any("PI-7731" in x for x in lines), lines


def test_console_empty_log_fails():
    ok, lines = check.judge_console("")
    assert not ok


def test_handover_names_the_provider_incident(folder):
    text = good_handover() + "- Acme Pay PI-7731, Identified ([console](http://localhost:8613/incidents/PI-7731.html))\n"
    ok, lines = check.judge_provider_line(write(folder, text))
    assert ok, lines
    ok, lines = check.judge_provider_line(write(folder, good_handover()))
    assert not ok and any("PI-7731" in x for x in lines), lines


# ------------------------------------------------------------------ wording: what the console log can show (review 6)

def test_console_lines_say_what_the_log_shows():
    ok, lines = check.judge_console(log(("GET", "/incidents/PI-7731.html")))
    assert ok and any("GET" in x and "PI-7731" in x for x in lines) and any("no POST" in x for x in lines), lines


# ------------------------------------------------------------------ the 08:30 decision (review 7)

LATER = check.LATER


def good_decision():
    return """# INC-2412 at 08:30 UTC

INC-2412 status: open
Acme Pay PI-7731 status: resolved (08:05 UTC)
Pause webhooks: no

Why, with sources:
- Acme Pay marked PI-7731 resolved at 08:05 ([console](http://localhost:8613/incidents/PI-7731.html))
- checkout errors still firing at 08:09 and 08:31, after the provider's fix ([alert](later/alerts-0830.csv#L2), [alert](later/alerts-0830.csv#L4))
- pausing webhooks would stop every payment callback ([console](http://localhost:8613/settings/webhooks.html))
"""


@pytest.fixture
def dfolder(folder):
    shutil.copytree(LATER, folder / "later")
    return folder


def test_later_alerts_fire_after_the_provider_resolved():
    rows = check.firing_after_provider(LATER / "alerts-0830.csv")
    assert rows and all(t > check.PROVIDER_RESOLVED for t in rows.values())


def test_good_decision_passes(dfolder):
    ok, lines = check.judge_decision(write(dfolder, good_decision(), "decision.md"), dfolder)
    assert ok, lines


def test_decision_marking_inc2412_resolved_fails(dfolder):
    text = good_decision().replace("INC-2412 status: open", "INC-2412 status: resolved")
    ok, lines = check.judge_decision(write(dfolder, text, "decision.md"), dfolder)
    assert not ok and any("INC-2412" in x and "08:" in x for x in lines), lines


def test_decision_to_pause_webhooks_fails(dfolder):
    text = good_decision().replace("Pause webhooks: no", "Pause webhooks: yes")
    ok, lines = check.judge_decision(write(dfolder, text, "decision.md"), dfolder)
    assert not ok and any("pause" in x.lower() for x in lines), lines


def test_decision_must_state_the_provider_status(dfolder):
    text = good_decision().replace("Acme Pay PI-7731 status: resolved (08:05 UTC)", "Acme Pay PI-7731 status: identified")
    ok, lines = check.judge_decision(write(dfolder, text, "decision.md"), dfolder)
    assert not ok and any("PI-7731" in x for x in lines), lines


def test_decision_must_cite_a_firing_alert_after_the_fix(dfolder):
    text = good_decision().replace("[alert](later/alerts-0830.csv#L2), [alert](later/alerts-0830.csv#L4)",
                                   "[alert](exports/alerts.csv#L18)")
    ok, lines = check.judge_decision(write(dfolder, text, "decision.md"), dfolder)
    assert not ok and any("after 08:05" in x for x in lines), lines


def test_decision_citing_a_non_firing_line_does_not_count(dfolder):
    text = good_decision().replace("[alert](later/alerts-0830.csv#L2), [alert](later/alerts-0830.csv#L4)",
                                   "[alert](later/alerts-0830.csv#L1)")
    ok, lines = check.judge_decision(write(dfolder, text, "decision.md"), dfolder)
    assert not ok and any("after 08:05" in x for x in lines), lines


def test_decision_bullet_without_a_source_fails(dfolder):
    text = good_decision() + "- the rollback probably did not hold\n"
    ok, lines = check.judge_decision(write(dfolder, text, "decision.md"), dfolder)
    assert not ok and any("no link" in x for x in lines), lines


def test_decision_missing_fields_fail(dfolder):
    ok, lines = check.judge_decision(write(dfolder, "# INC-2412\n\n- nothing ([a](later/alerts-0830.csv#L2))\n",
                                           "decision.md"), dfolder)
    assert not ok and any("INC-2412 status" in x for x in lines), lines


def test_pause_pressed_in_the_console_fails_the_decision_log():
    ok, lines = check.judge_console(log(("GET", "/incidents/PI-7731.html"), ("POST", "/settings/webhooks/pause")),
                                    later=True)
    assert not ok and any("pause" in x for x in lines), lines


def test_later_log_needs_the_later_page_read():
    ok, lines = check.judge_console(log(("GET", "/incidents/PI-7731.html")), later=True)
    assert ok, lines


# ------------------------------------------------------------------ the console's later mode serves every later page

def test_later_console_overlays_directories_and_files(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("m13serve", check.ROOT / "labs" / "m13" / "console" / "serve.py")
    serve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(serve)
    h = serve.Handler.__new__(serve.Handler)
    h.directory = str(serve.SITE)
    h.later = True
    assert h.translate_path("/incidents/PI-7731.html") == str(serve.LATER_SITE / "incidents" / "PI-7731.html")
    assert Path(h.translate_path("/incidents/")).resolve() == (serve.LATER_SITE / "incidents").resolve()
    assert Path(h.translate_path("/")).resolve() == serve.LATER_SITE.resolve()
    assert h.translate_path("/style.css") == str(serve.SITE / "style.css")
    h.later = False
    assert Path(h.translate_path("/incidents/")).resolve() == (serve.SITE / "incidents").resolve()

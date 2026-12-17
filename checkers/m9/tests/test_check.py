"""Offline tests for the M9 outcome checker: no Prometheus, no Grafana, no services. Live calls are replaced by
small fakes; time is a fake clock."""
from pathlib import Path

import pytest

from checkers.m9 import check as c

SPEC = """
period_days = 30
time_scale = 12
scrape_interval_seconds = 5

[[slo]]
name = "order-placement"
service = "orders-api"
user_action = "a customer places an order"
code_path = "orders-api/src/routes.py:create_order"
objective = 0.995
total = 'http_requests_total{job="orders-api",method="POST",route="/api/v1/orders"}'
errors = 'http_requests_total{job="orders-api",method="POST",route="/api/v1/orders",status=~"5.."}'
why = "placing an order is what the shop is for"

[[slo]]
name = "stock-lookup"
service = "inventory-api"
user_action = "a customer sees whether a product is in stock"
code_path = "inventory-api/internal/handler/handler.go:/api/v1/products/{id}"
objective = 0.99
total = 'http_requests_total{job="inventory-api",method="GET",route="/api/v1/products/{id}"}'
errors = 'http_requests_total{job="inventory-api",method="GET",route="/api/v1/products/{id}",status=~"5.."}'
why = "a lookup that fails shows the product as unavailable"
"""


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "orders-api/src").mkdir(parents=True)
    (tmp_path / "orders-api/src/routes.py").write_text("async def create_order(req):\n    pass\n")
    (tmp_path / "inventory-api/internal/handler").mkdir(parents=True)
    (tmp_path / "inventory-api/internal/handler/handler.go").write_text('r.Get("/api/v1/products/{id}", h)\n')
    (tmp_path / "observability/prometheus/rules").mkdir(parents=True)
    (tmp_path / "observability/slo.toml").write_text(SPEC)
    rules = c.burn_rules().render_rules(c.burn_rules().load_spec_text(SPEC), source="slo.toml")
    (tmp_path / "observability/prometheus/rules/slo.yml").write_text(rules)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/slo.md").write_text("# Objectives\n## order-placement\nwhy...\n## stock-lookup\nwhy...\n")
    return tmp_path


# --- slo: the objectives, from the repository ----------------------------------------------------------------

def test_slo_passes_on_a_complete_repository(repo):
    ok, notes = c.judge_slo(repo)
    assert ok, notes


def test_slo_code_path_must_exist(repo):
    (repo / "orders-api/src/routes.py").write_text("async def place(req):\n    pass\n")
    ok, notes = c.judge_slo(repo)
    assert not ok
    assert any("create_order" in n for n in notes)


def test_slo_code_path_file_must_exist(repo):
    (repo / "inventory-api/internal/handler/handler.go").unlink()
    ok, notes = c.judge_slo(repo)
    assert not ok
    assert any("handler.go" in n for n in notes)


def test_slo_rules_must_be_generated_not_hand_edited(repo):
    rules = repo / "observability/prometheus/rules/slo.yml"
    rules.write_text(rules.read_text().replace("0.072", "0.05"))
    ok, notes = c.judge_slo(repo)
    assert not ok
    assert any("generate" in n for n in notes)


def test_slo_each_service_needs_an_objective(repo):
    spec = SPEC.split("[[slo]]")
    (repo / "observability/slo.toml").write_text(spec[0] + "[[slo]]" + spec[1])
    rules = c.burn_rules().render_rules(c.burn_rules().load_spec_text(spec[0] + "[[slo]]" + spec[1]), "slo.toml")
    (repo / "observability/prometheus/rules/slo.yml").write_text(rules)
    ok, notes = c.judge_slo(repo, services=("orders-api", "inventory-api"))
    assert not ok
    assert any("inventory-api" in n for n in notes)


def test_slo_document_names_every_objective(repo):
    (repo / "docs/slo.md").write_text("# Objectives\n## order-placement\n")
    ok, notes = c.judge_slo(repo)
    assert not ok
    assert any("stock-lookup" in n and "slo.md" in n for n in notes)


def test_slo_refused_spec_is_reported(repo):
    (repo / "observability/slo.toml").write_text(SPEC.replace("objective = 0.995", "objective = 1.0"))
    ok, notes = c.judge_slo(repo)
    assert not ok
    assert any("objective" in n for n in notes)


def test_draft_needs_only_names_actions_and_code(repo):
    draft = repo / "draft.toml"
    draft.write_text('[[slo]]\nname = "order-placement"\nservice = "orders-api"\n'
                     'user_action = "a customer places an order"\ncode_path = "orders-api/src/routes.py:create_order"\n'
                     'good = "2xx, and 4xx such as 409: the customer was answered"\n'
                     'bad = "5xx"\n')
    ok, notes = c.judge_draft(draft, repo)
    assert not ok  # one service only
    assert any("inventory-api" in n for n in notes)


def test_draft_counts_409_as_bad_is_flagged(repo):
    draft = repo / "draft.toml"
    draft.write_text('[[slo]]\nname = "a"\nservice = "orders-api"\nuser_action = "order"\n'
                     'code_path = "orders-api/src/routes.py:create_order"\ngood = "2xx"\nbad = "4xx and 5xx"\n'
                     '[[slo]]\nname = "b"\nservice = "inventory-api"\nuser_action = "stock"\n'
                     'code_path = "inventory-api/internal/handler/handler.go:/api/v1/products/{id}"\n'
                     'good = "2xx and 404"\nbad = "5xx"\n')
    ok, notes = c.judge_draft(draft, repo)
    assert not ok
    assert any("409" in n or "4xx" in n for n in notes)


# --- metrics: both services measured ---------------------------------------------------------------------------

def series(job, name, **labels):
    return {"__name__": name, "job": job, **labels}


def test_metrics_pass_with_request_counters_by_status():
    up = {"orders-api": 1, "inventory-api": 1}
    found = [series("orders-api", "http_requests_total", status="200"),
             series("inventory-api", "http_requests_total", code="500")]
    ok, notes = c.judge_metrics(up, found, jobs=("orders-api", "inventory-api"))
    assert ok, notes


def test_metrics_fail_when_a_target_is_down():
    ok, notes = c.judge_metrics({"orders-api": 1, "inventory-api": 0},
                                [series("orders-api", "http_requests_total", status="200")],
                                jobs=("orders-api", "inventory-api"))
    assert not ok
    assert any("inventory-api" in n and "down" in n for n in notes)


def test_metrics_fail_without_an_outcome_label():
    up = {"orders-api": 1, "inventory-api": 1}
    found = [series("orders-api", "http_requests_total", status="200"),
             series("inventory-api", "go_gc_duration_seconds_count")]
    ok, notes = c.judge_metrics(up, found, jobs=("orders-api", "inventory-api"))
    assert not ok
    assert any("inventory-api" in n and "request counter" in n for n in notes)


def test_metrics_fail_when_job_missing():
    ok, notes = c.judge_metrics({"orders-api": 1}, [series("orders-api", "http_requests_total", status="200")],
                                jobs=("orders-api", "inventory-api"))
    assert not ok


# --- alerts: watching for the fast-burn page --------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def alert(name, state, severity="page", burn="fast", slo="order-placement"):
    return {"labels": {"alertname": name, "severity": severity, "burn": burn, "slo": slo}, "state": state}


def test_watch_returns_first_firing_page_per_alert():
    clock = Clock()

    def fetch():
        if clock.t < 40:
            return []
        if clock.t < 60:
            return [alert("StockLookupFastBurn", "firing", slo="stock-lookup")]
        return [alert("StockLookupFastBurn", "firing", slo="stock-lookup"), alert("OrderPlacementFastBurn", "firing"),
                alert("OrderPlacementBudgetBurn1d", "firing", severity="ticket", burn="day")]

    fired = c.watch_pages(fetch, seconds=120, every=5, clock=clock)
    assert fired == {"StockLookupFastBurn": 40, "OrderPlacementFastBurn": 60}


def test_watch_ignores_pending_and_ticket_alerts():
    clock = Clock()
    fired = c.watch_pages(lambda: [alert("X", "pending"), alert("Y", "firing", severity="ticket")],
                          seconds=30, every=5, clock=clock)
    assert fired == {}


def test_watch_can_stop_at_first_page():
    clock = Clock()
    fired = c.watch_pages(lambda: [alert("X", "firing")] if clock.t >= 10 else [], seconds=300, every=5,
                          clock=clock, stop_on_first=True)
    assert fired == {"X": 10}
    assert clock.t == 10


def test_judge_fire_pass_and_timing():
    ok, notes = c.judge_fire({"OrderPlacementFastBurn": 47.0}, within=300, delivered={"OrderPlacementFastBurn"},
                             failed=31, total=180)
    assert ok
    assert any("47 s" in n for n in notes)


def test_judge_fire_fails_when_nothing_fired():
    ok, notes = c.judge_fire({}, within=300, delivered=set(), failed=50, total=200)
    assert not ok
    assert any("no fast-burn page" in n for n in notes)


def test_judge_fire_fails_when_fault_never_reached_customers():
    ok, notes = c.judge_fire({}, within=300, delivered=set(), failed=0, total=200)
    assert not ok
    assert any("no failed requests" in n for n in notes)


def test_judge_fire_needs_alertmanager_delivery():
    ok, notes = c.judge_fire({"A": 30.0}, within=300, delivered=set(), failed=10, total=100)
    assert not ok
    assert any("Alertmanager" in n for n in notes)


def test_judge_fire_too_slow():
    ok, notes = c.judge_fire({"A": 400.0}, within=300, delivered={"A"}, failed=10, total=100)
    assert not ok


def test_judge_blip_quiet_pass():
    ok, notes = c.judge_blip({}, failed=6, total=150)
    assert ok
    assert any("6" in n for n in notes)


def test_judge_blip_page_fails():
    ok, notes = c.judge_blip({"OrderPlacementFastBurn": 20.0}, failed=6, total=150)
    assert not ok


def test_judge_blip_without_errors_proves_nothing():
    ok, notes = c.judge_blip({}, failed=0, total=150)
    assert not ok
    assert any("did not reach" in n for n in notes)


def test_fast_page_rules_found():
    groups = [{"rules": [{"type": "alerting", "name": "A", "labels": {"severity": "page", "burn": "fast"}},
                         {"type": "recording", "name": "slo:error_ratio:rate5m"}]}]
    assert c.fast_page_rules(groups) == ["A"]
    assert c.fast_page_rules([{"rules": [{"type": "alerting", "name": "B", "labels": {"severity": "warning"}}]}]) == []


# --- an objective that cannot see its own service's failures ---------------------------------------------------

def test_blind_objective_is_flagged():
    slos = [{"name": "place-order", "service": "orders-api"}, {"name": "stock-read", "service": "inventory-api"}]
    job_5xx = {"orders-api": 31.0, "inventory-api": 707.0}
    slo_errors = {"place-order": 31.0, "stock-read": 0.0}
    ok, notes = c.judge_seen(slos, job_5xx, slo_errors, caused={"orders-api": 31, "inventory-api": 200})
    assert not ok
    assert any("stock-read" in n and "707" in n for n in notes)


def test_objectives_that_see_their_failures_pass():
    slos = [{"name": "place-order", "service": "orders-api"}]
    ok, notes = c.judge_seen(slos, {"orders-api": 31.0}, {"place-order": 25.0}, caused={"orders-api": 30})
    assert ok


def test_objective_of_an_untouched_service_is_not_judged():
    slos = [{"name": "x", "service": "orders-api"}]
    ok, notes = c.judge_seen(slos, {"orders-api": 0.0}, {"x": 0.0}, caused={"orders-api": 0})
    assert ok


def test_failures_prometheus_never_saw_are_flagged():
    # the checker's own stock reads failed, yet Prometheus counted no 5xx at all on inventory-api
    slos = [{"name": "stock-read", "service": "inventory-api"}]
    ok, notes = c.judge_seen(slos, {"inventory-api": 0.0}, {"stock-read": 0.0}, caused={"inventory-api": 20})
    assert not ok
    assert any("20" in n and "Prometheus" in n for n in notes)


def test_shopper_counts_failures_per_service():
    shop = c.Shopper("http://o", "http://i")
    shop._count("orders-api", 503)
    shop._count("inventory-api", 500)
    shop._count("inventory-api", 200)
    snap = shop.snapshot()
    assert snap["total"] == 3 and snap["failed"] == 2
    assert snap["failed_by"] == {"orders-api": 1, "inventory-api": 1}


def test_selector_metric_name():
    assert c.metric_name('http_requests_total{job="a",status=~"5.."}') == "http_requests_total"
    assert c.metric_name("foo_total") == "foo_total"


def test_watch_measures_from_a_given_start():
    clock = Clock()
    clock.t = 20.0          # the watch starts 20 s after the blip began
    fired = c.watch_pages(lambda: [alert("X", "firing")], seconds=30, every=5, clock=clock, start=0.0)
    assert fired == {"X": 20.0}


# --- your call: a latency objective ---------------------------------------------------------------------------

def test_yourcall_needs_a_latency_objective():
    slos = [{"name": "place-order", "service": "orders-api", "errors": "x"}]
    ok, notes = c.judge_yourcall(slos, fired={}, fired_slos={})
    assert not ok
    assert any("latency objective" in n for n in notes)


def test_yourcall_latency_page_fires():
    slos = [{"name": "place-order", "service": "orders-api", "errors": "x"},
            {"name": "place-order-fast", "service": "orders-api", "good": "y"}]
    ok, notes = c.judge_yourcall(slos, fired={"PlaceOrderFastFastBurn": 80.0},
                                 fired_slos={"PlaceOrderFastFastBurn": "place-order-fast"})
    assert ok
    assert any("80 s" in n for n in notes)


def test_yourcall_error_page_alone_does_not_count():
    slos = [{"name": "a", "service": "orders-api", "errors": "x"}, {"name": "b", "service": "orders-api", "good": "y"}]
    ok, notes = c.judge_yourcall(slos, fired={"AFastBurn": 30.0}, fired_slos={"AFastBurn": "a"})
    assert not ok


def test_history_too_short_for_the_long_window():
    msg = c.judge_history(samples=20, long_seconds=300, scrape_seconds=5)
    assert msg and "wait" in msg


def test_history_long_enough():
    assert c.judge_history(samples=59, long_seconds=300, scrape_seconds=5) is None


def test_watch_stops_when_every_expected_page_fired():
    clock = Clock()

    def fetch():
        out = []
        if clock.t >= 35:
            out.append(alert("StockReadFastBurn", "firing", slo="stock-read"))
        if clock.t >= 70:
            out.append(alert("PlaceOrderFastBurn", "firing"))
        return out
    fired = c.watch_pages(fetch, seconds=300, every=5, clock=clock, expect={"StockReadFastBurn", "PlaceOrderFastBurn"})
    assert fired == {"StockReadFastBurn": 35, "PlaceOrderFastBurn": 70}
    assert clock.t == 70


# --- the blip: judged from Prometheus's own record of every rule evaluation, from the fault on -----------------

def alerts_matrix(*series):
    """A range-vector answer for ALERTS{alertstate="firing"}[...]: (labels, [timestamps])."""
    return [{"metric": {"__name__": "ALERTS", "alertstate": "firing", **labels},
             "values": [[t, "1"] for t in ts]} for labels, ts in series]


def test_history_finds_a_page_that_fired_and_resolved_before_the_watch():
    # fault at t=1000; a fast page fired at 1005 and 1010 and was gone by the time a poll at 1020 could see it
    m = alerts_matrix(({"alertname": "StockReadFastBurn", "severity": "page", "burn": "fast"}, [1005.0, 1010.0]))
    fast, other = c.pages_from_history(m, fault_start=1000.0)
    assert fast == {"StockReadFastBurn": 5.0}
    assert other == {}


def test_history_ignores_samples_before_the_fault_and_reports_other_pages():
    m = alerts_matrix(({"alertname": "A", "severity": "page", "burn": "fast"}, [990.0]),
                      ({"alertname": "StockReadSlowBurn", "severity": "page", "burn": "slow"}, [1030.0]),
                      ({"alertname": "T", "severity": "ticket", "burn": "day"}, [1030.0]))
    fast, other = c.pages_from_history(m, fault_start=1000.0)
    assert fast == {}
    assert set(other) == {"StockReadSlowBurn"}


def test_coverage_counts_rule_evaluations():
    # 110 s at one evaluation every 5 s: 22 expected; 21 is enough, 10 is not
    assert c.judge_coverage(evaluations=21, seconds=110, interval=5) is None
    msg = c.judge_coverage(evaluations=10, seconds=110, interval=5)
    assert msg and "10" in msg and "22" in msg


def test_blip_pass_states_what_was_observed():
    ok, notes = c.judge_blip({}, failed=6, total=150, evaluations=22, seconds=110)
    assert ok
    assert any("22 rule evaluations" in n and "110 s" in n for n in notes)


def test_blip_page_seen_only_in_history_fails():
    ok, notes = c.judge_blip({"StockReadFastBurn": 5.0}, failed=6, total=150, evaluations=22, seconds=110)
    assert not ok
    assert any("StockReadFastBurn" in n and "5 s" in n for n in notes)


# --- other pages (the slow burn): judged only when their long window is full -------------------------------------

def test_slow_page_on_a_full_window_fails_the_blip():
    ok, notes = c.judge_other_pages({"StockReadSlowBurn": {"severity": "page", "burn": "slow"}},
                                    held_seconds=1800, long_seconds=1800)
    assert not ok
    assert any("StockReadSlowBurn" in n and "full" in n for n in notes)


def test_slow_page_on_a_part_empty_window_is_reported_not_judged():
    ok, notes = c.judge_other_pages({"StockReadSlowBurn": {"severity": "page", "burn": "slow"}},
                                    held_seconds=400, long_seconds=1800)
    assert ok
    assert any("not judged" in n and "400" in n and "1800" in n for n in notes)


def test_no_slow_page_on_a_full_window_is_said():
    ok, notes = c.judge_other_pages({}, held_seconds=1800, long_seconds=1800)
    assert ok
    assert any("no slow-burn page" in n for n in notes)


def test_no_slow_page_on_a_part_empty_window_says_nothing_much():
    ok, notes = c.judge_other_pages({}, held_seconds=400, long_seconds=1800)
    assert ok
    assert any("400" in n for n in notes)


def test_slow_page_on_a_window_holding_an_earlier_fault_is_not_judged():
    # a full window, but it still holds the errors of an earlier fault test: the blip is not alone in it
    ok, notes = c.judge_other_pages({"StockReadSlowBurn": {"severity": "page", "burn": "slow"}},
                                    held_seconds=1800, long_seconds=1800, earlier_errors=412.0)
    assert ok
    assert any("not judged" in n and "412" in n for n in notes)


# --- a fast-burn window that still holds an earlier fault test: refuse, do not judge -------------------------------

def test_window_with_earlier_errors_is_refused():
    msg = c.judge_clean_window(earlier_errors=644.0, long_seconds=300)
    assert msg and "644" in msg and "300 s" in msg and "wait" in msg


def test_clean_window_is_accepted():
    assert c.judge_clean_window(earlier_errors=0.0, long_seconds=300) is None


def test_all_waits_for_the_blip_to_leave_the_window():
    clock = Clock()
    left = iter([300.0, 120.0, 4.0, 0.0])
    waited = c.wait_clean(lambda: next(left), limit=330, every=10, clock=clock)
    assert waited == 30 and clock.t == 30


def test_wait_clean_gives_up_at_the_limit():
    clock = Clock()
    waited = c.wait_clean(lambda: 50.0, limit=60, every=10, clock=clock)
    assert waited is None

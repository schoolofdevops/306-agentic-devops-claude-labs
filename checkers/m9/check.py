"""M9 outcome checker: are both services measured, does every objective protect a named user action, and does a
real fault page within the window while a harmless blip does not?

Modes (run from the labs repository, with the stack from labs/m9/up.sh running where a mode needs it):

    python -m checkers.m9.check draft --file ~/northstar/slo-draft.toml --repo ~/northstar
        Your turn first: one objective per service, each naming a user action and a code path that exists, with
        4xx answers (such as 409 "insufficient stock") not counted as failures.
    python -m checkers.m9.check slo --repo ~/northstar
        observability/slo.toml: every objective names its user action and a code path that exists in the repo; an
        objective for each service; the alert rules are exactly what burn_rules.py generates from the file (no
        hand-written threshold); docs/slo.md names every objective.
    python -m checkers.m9.check metrics [--prometheus URL]
        Prometheus scrapes both services, and each exposes a request counter labelled by outcome (status/code).
    python -m checkers.m9.check blip --repo ~/northstar [--prometheus URL --alertmanager URL --orders URL --inventory URL]
        Drives traffic, fails EVERY inventory call for 10 s, then watches for 90 s more. No fast-burn page may fire
        from the moment the fault is switched on: judged from Prometheus's stored ALERTS series (one sample per rule
        evaluation while an alert fires), so a page that fired and resolved between two polls still counts, and only
        if Prometheus evaluated the rules all through that interval.
    python -m checkers.m9.check fire --repo ~/northstar [same URLs] [--error-rate 0.7] [--within 300]
        Drives traffic, fails 70% of inventory calls: a fast-burn page must fire within the window and reach
        Alertmanager. Prints how long it took. The fault is always removed at the end.
        Slow-burn pages fail the blip only when Prometheus held at least 90% of their long window (30 minutes at the
        lab's time scale) before the blip and the objectives counted no errors in it; otherwise they are reported
        with the reason they are not judged.
    Both (and yourcall) refuse to start while the fast-burn window is not full, still holds errors from an earlier
    fault test, or has a fast-burn page firing.
    In both, every objective whose service answered with 5xx must have counted some of them (more than 0): an
    objective that counts none cannot see its own failures, and its "quiet" proves nothing. "Some" is all this
    proves: not that it counted every failure.
    python -m checkers.m9.check yourcall --repo ~/northstar [--latency-ms 3000] [--within 300]
        Your call: slo passes, and with inventory-api 3000 ms slow (no errors) a fast-burn page fires from a latency
        objective (one with a `good` selector).
    python -m checkers.m9.check traffic [--seconds 1800]
        Not a check: steady customer traffic (an order a second, two stock lookups a second) for dashboards to show.
    python -m checkers.m9.check all --repo ~/northstar
        slo, metrics, blip, then fire (blip first: after a real fault the long window stays hot for minutes). Between
        the two it waits (up to about 5 minutes) for the blip's errors to leave the fast-burn window.

A "fast-burn page" is any alerting rule labelled severity="page" and burn="fast" (what burn_rules.py writes). The
checker never compares your files with an answer. URLs default to the ports in PROMETHEUS_PORT, ALERTMANAGER_PORT,
ORDERS_API_PORT and INVENTORY_API_PORT (9090, 9093, 8080, 8081).
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABS = HERE.parents[1]
BURN_RULES = LABS / "skills" / "observability-setup" / "scripts" / "burn_rules.py"
SERVICES = ("orders-api", "inventory-api")
OUTCOME_LABELS = ("status", "code", "status_code", "http_status")


def burn_rules():
    spec = importlib.util.spec_from_file_location("burn_rules", BURN_RULES)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def report(title, ok, notes):
    print(f"{'PASS' if ok else 'NOT yet'}  {title}")
    for n in notes:
        print(f"        - {n}")
    return ok


# --- the objectives, read from the repository ------------------------------------------------------------------

def code_path_problem(repo, code_path):
    path, _, symbol = code_path.partition(":")
    f = Path(repo) / path.strip()
    if not path.strip() or not f.is_file():
        return f"code_path {code_path}: {path or '(empty)'} is not a file in the repository"
    if symbol.strip() and symbol.strip() not in f.read_text(errors="replace"):
        return f"code_path {code_path}: {symbol.strip()} does not appear in {path}"
    return None


def judge_slo(repo, services=SERVICES):
    repo = Path(repo)
    notes = []
    spec_file = repo / "observability" / "slo.toml"
    rules_file = repo / "observability" / "prometheus" / "rules" / "slo.yml"
    br = burn_rules()
    try:
        spec = br.load_spec(spec_file)
    except (br.SpecError, OSError) as exc:
        return False, [f"observability/slo.toml refused: {exc}"]
    for slo in spec["slo"]:
        problem = code_path_problem(repo, slo["code_path"])
        if problem:
            notes.append(f"{slo['name']}: {problem}")
    covered = {slo["service"] for slo in spec["slo"]}
    for s in services:
        if s not in covered:
            notes.append(f"no objective for {s}: each service needs one, tied to a user action")
    want = br.render_rules(spec, source=spec_file.name)
    try:
        have = rules_file.read_text()
    except OSError:
        have = None
    if have is None:
        notes.append("observability/prometheus/rules/slo.yml is missing: generate it with burn_rules.py")
    elif have != want:
        notes.append("observability/prometheus/rules/slo.yml is not what burn_rules.py generates from slo.toml "
                     "(a hand-edited threshold, or the spec changed): generate it again")
    doc = repo / "docs" / "slo.md"
    text = doc.read_text() if doc.is_file() else ""
    if not text:
        notes.append("docs/slo.md is missing: say why each objective was chosen")
    for slo in spec["slo"]:
        if text and slo["name"] not in text:
            notes.append(f"docs/slo.md does not name {slo['name']}")
    if not notes:
        names = ", ".join(f"{s['name']} ({s['service']}, {s['objective']:.2%})" for s in spec["slo"])
        notes.append(f"objectives: {names}; rules generated by burn_rules.py at time scale {spec['time_scale']}")
        return True, notes
    return False, notes


def judge_draft(draft, repo, services=SERVICES):
    notes = []
    try:
        data = tomllib.loads(Path(draft).read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return False, [f"cannot read {draft}: {exc}"]
    slos = data.get("slo") or []
    if not slos:
        return False, ["no [[slo]] entries"]
    for slo in slos:
        name = slo.get("name", "?")
        for key in ("service", "user_action", "code_path", "good", "bad"):
            if not str(slo.get(key, "")).strip():
                notes.append(f"{name}: {key} is missing")
        if slo.get("code_path"):
            problem = code_path_problem(repo, slo["code_path"])
            if problem:
                notes.append(f"{name}: {problem}")
        if re.search(r"4xx|4\.\.|\b4\d\d\b", str(slo.get("bad", ""))):
            notes.append(f"{name}: counts a 4xx answer as a failure; a 409 'insufficient stock' or a 404 for an "
                         f"unknown product is the service answering correctly")
    covered = {slo.get("service") for slo in slos}
    for s in services:
        if s not in covered:
            notes.append(f"no objective for {s}")
    return (not notes), (notes or [f"{len(slos)} objectives, each with a user action and a code path that exists"])


# --- Prometheus, Alertmanager and the services, over HTTP -------------------------------------------------------

def http(method, url, body=None, timeout=15):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw and raw[:1] in b"[{" else raw)
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def prom_query(prom, q):
    status, body = http("GET", f"{prom}/api/v1/query?" + urllib.parse.urlencode({"query": q}))
    if status != 200 or not isinstance(body, dict):
        raise RuntimeError(f"Prometheus answered {status} to {q}")
    return body["data"]["result"]


def judge_metrics(up, found, jobs=SERVICES):
    notes, ok = [], True
    for job in jobs:
        if job not in up:
            notes.append(f"{job}: Prometheus has no scrape job of that name")
            ok = False
            continue
        if up[job] != 1:
            notes.append(f"{job}: target is down (up = {up[job]})")
            ok = False
        counters = sorted({s["__name__"] for s in found if s.get("job") == job and s["__name__"].endswith("_total")
                           and any(k in s for k in OUTCOME_LABELS)})
        if not counters:
            notes.append(f"{job}: no request counter labelled by outcome (status or code)")
            ok = False
        elif up[job] == 1:
            notes.append(f"{job}: up, {', '.join(counters)}")
    return ok, notes


def fetch_metrics(prom, jobs=SERVICES):
    up = {r["metric"]["job"]: int(float(r["value"][1])) for r in prom_query(prom, "up") if "job" in r["metric"]}
    found = []
    for job in jobs:
        for r in prom_query(prom, f'{{job="{job}",__name__=~".+_total"}}'):
            found.append(r["metric"])
    return up, found


def fast_page_rules(groups):
    return [r["name"] for g in groups for r in g.get("rules", [])
            if r.get("type") == "alerting" and r.get("labels", {}).get("severity") == "page"
            and r.get("labels", {}).get("burn") == "fast"]


def prom_rule_groups(prom):
    status, body = http("GET", f"{prom}/api/v1/rules")
    if status != 200:
        raise RuntimeError(f"Prometheus answered {status} to /api/v1/rules")
    return body["data"]["groups"]


def prom_alerts(prom):
    status, body = http("GET", f"{prom}/api/v1/alerts")
    if status != 200:
        raise RuntimeError(f"Prometheus answered {status} to /api/v1/alerts")
    return body["data"]["alerts"]


def prom_alert_history(prom, seconds):
    """Every stored ALERTS{alertstate="firing"} sample of the last `seconds`, with its timestamp."""
    return prom_query(prom, f'ALERTS{{alertstate="firing"}}[{int(seconds)}s]')


def prom_evaluations(prom, record, seconds):
    """How many times Prometheus evaluated the rule group that writes `record`, over the last `seconds`."""
    res = prom_query(prom, f'max(count_over_time({record}[{int(seconds)}s]))')
    return int(float(res[0]["value"][1])) if res else 0


def is_fast_page(a):
    return a["labels"].get("severity") == "page" and a["labels"].get("burn") == "fast"


class RealClock:
    now = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)


def watch_pages(fetch, seconds, every=5, clock=RealClock, stop_on_first=False, start=None, expect=None):
    """Poll alerts for `seconds`; return {alertname: seconds after `start` (default: now) when first seen firing} for
    fast-burn pages."""
    begin = clock.now()
    start = begin if start is None else start
    fired = {}
    while True:
        waited = clock.now() - begin
        elapsed = clock.now() - start
        for a in fetch():
            if a.get("state") == "firing" and is_fast_page(a):
                fired.setdefault(a["labels"]["alertname"], round(elapsed, 1))
        if (stop_on_first and fired) or (expect and expect <= set(fired)) or waited >= seconds:
            return fired
        clock.sleep(every)


def am_alert_names(am):
    status, body = http("GET", f"{am}/api/v2/alerts?active=true")
    if status != 200:
        return set()
    return {a["labels"].get("alertname") for a in body}


def judge_fire(fired, within, delivered, failed, total):
    notes = [f"traffic during the test: {total} requests, {failed} failed"]
    if failed == 0:
        notes.append("no failed requests: the fault never reached the services, so this run proves nothing")
        return False, notes
    if not fired:
        notes.append(f"no fast-burn page fired within {within} s of the fault")
        return False, notes
    ok = True
    for name, t in sorted(fired.items(), key=lambda kv: kv[1]):
        late = t > within
        ok = ok and not late
        notes.append(f"{name} fired {t:.0f} s after the fault{' (too late)' if late else ''}"
                     f"{'; Alertmanager has it' if name in delivered else '; NOT in Alertmanager'}")
    if not delivered & set(fired):
        notes.append("Prometheus fired the alert but Alertmanager never received it: check the alerting section of "
                     "prometheus.yml")
        ok = False
    return ok, notes


def judge_other_pages(seen, held_seconds, long_seconds, earlier_errors=0.0):
    """Pages that are not fast burns (the slow burn: 30 minutes at the lab's time scale). A short blip should page
    nobody, but a long window that is mostly empty makes a blip look bigger, and one that still holds an earlier fault
    test is not judging the blip alone: judge them only when Prometheus held (nearly) the whole long window before the
    blip and the objectives counted no errors in it; otherwise report them and say why they are not judged."""
    window = f"its {int(long_seconds)} s window"
    if held_seconds >= 0.9 * long_seconds and earlier_errors >= 1:
        names = ", ".join(sorted(seen)) or "no slow-burn page"
        return True, [f"slow burn not judged ({names}): {window} still held about {earlier_errors:.0f} errors from "
                      f"before the blip (an earlier fault test), so the blip was not alone in it"]
    full = held_seconds >= 0.9 * long_seconds
    if not seen:
        if full:
            return True, [f"no slow-burn page either; {window} was full (about {int(held_seconds)} s of samples)"]
        return True, [f"slow burn not judged: {window} held only about {int(held_seconds)} s of samples"]
    notes = []
    for name, labels in sorted(seen.items()):
        what = f"{name} ({labels.get('burn', '?')} burn, severity {labels.get('severity')})"
        if full:
            notes.append(f"{what} fired with {window} full (about {int(held_seconds)} s of samples): a short blip "
                         f"should not page anyone")
        else:
            notes.append(f"also firing: {what}; not judged here: {window} held only about {int(held_seconds)} s of "
                         f"samples, so the blip weighed more than it would in a full window")
    return not full, notes


def pages_from_history(matrix, fault_start):
    """From Prometheus's stored ALERTS{alertstate="firing"} samples (one per rule evaluation while an alert fires):
    {fast-burn page: seconds after the fault when first recorded firing}, and {other page: labels}. Samples from
    before the fault are ignored."""
    fast, other = {}, {}
    for series in matrix:
        labels = series["metric"]
        times = [float(t) for t, _ in series.get("values", []) if float(t) >= fault_start]
        if not times or labels.get("severity") != "page":
            continue
        name = labels.get("alertname", "?")
        if labels.get("burn") == "fast":
            fast[name] = min(fast.get(name, float("inf")), round(min(times) - fault_start, 1))
        else:
            other[name] = labels
    return fast, other


def judge_coverage(evaluations, seconds, interval):
    """A quiet record proves something only if Prometheus evaluated the rules all through the interval."""
    expected = int(seconds // interval)
    if evaluations < int(expected * 0.9):
        return (f"Prometheus evaluated the alert rules only {evaluations} times in the {int(seconds)} s from the fault "
                f"on, where {expected} were due (one every {interval} s): it was stalled, so a quiet result proves "
                f"nothing. Run again")
    return None


def judge_blip(fired, failed, total, evaluations=None, seconds=None):
    notes = [f"traffic during the test: {total} requests, {failed} failed during the blip"]
    if failed == 0:
        notes.append("the blip did not reach the services (no failed requests): this run proves nothing")
        return False, notes
    if fired:
        for name, t in sorted(fired.items(), key=lambda kv: kv[1]):
            notes.append(f"{name} was firing {t:.0f} s after the blip started: a short blip should not page anyone")
        return False, notes
    if evaluations is not None:
        notes.append(f"no fast-burn page in any of the {evaluations} rule evaluations Prometheus recorded in the "
                     f"{int(seconds)} s from the start of the blip to the end of the watch")
    else:
        notes.append("no fast-burn page: the long window kept a short blip from paging")
    return True, notes


def metric_name(selector):
    return selector.split("{", 1)[0].strip()


def judge_seen(slos, job_5xx, slo_errors, caused):
    """During a fault, compare three counts per service: the failed requests the checker itself made (caused), the
    5xx Prometheus counted for the service (job_5xx), and the errors each objective counted (slo_errors). A failure
    the checker saw but Prometheus did not, or that Prometheus saw but the objective did not, makes the objective's
    quiet meaningless."""
    notes, ok = [], True
    for slo in slos:
        name, job = slo["name"], slo["service"]
        made, served, seen = caused.get(job, 0), job_5xx.get(job, 0.0), slo_errors.get(name, 0.0)
        if made <= 0 and served <= 0:
            continue
        if made > 0 and served <= 0:
            ok = False
            notes.append(f"{name}: {made} of the checker's requests to {job} failed, and Prometheus counted no 5xx "
                         f"for {job} at all: the failures never reached a series it could rate (is /metrics answered "
                         f"during the fault? does the error series exist before the first error?)")
        elif seen <= 0:
            ok = False
            notes.append(f"{name} counted 0 errors while {job} answered about {served:.0f} requests with 5xx: its "
                         f"selector cannot see these failures (look at the labels the failed requests carry)")
        else:
            notes.append(f"{name} counted about {seen:.0f} errors ({job}: about {served:.0f} 5xx in Prometheus, "
                         f"{made} failed requests from the checker)")
    return ok, notes


def fetch_seen(prom, repo, seconds):
    """Per objective with an `errors` selector: its errors, and its service's 5xx, over the last `seconds`."""
    try:
        spec = burn_rules().load_spec(Path(repo) / "observability" / "slo.toml")
    except Exception:  # no spec: nothing to compare
        return None
    slos = [s for s in spec["slo"] if "errors" in s]
    job_5xx, slo_errors = {}, {}
    w = f"{int(seconds)}s"
    for slo in slos:
        name = metric_name(slo["total"])
        res = prom_query(prom, f'sum(increase({name}{{job="{slo["service"]}",status=~"5.."}}[{w}]))')
        job_5xx[slo["service"]] = float(res[0]["value"][1]) if res else 0.0
        res = prom_query(prom, f'sum(increase({slo["errors"]}[{w}]))')
        slo_errors[slo["name"]] = float(res[0]["value"][1]) if res else 0.0
    return slos, job_5xx, slo_errors


def judge_yourcall(slos, fired, fired_slos):
    latency = [s["name"] for s in slos if "good" in s]
    if not latency:
        return False, ["no latency objective in observability/slo.toml (an objective with a `good` selector)"]
    hits = {a: t for a, t in fired.items() if fired_slos.get(a) in latency}
    if not hits:
        return False, [f"no fast-burn page from a latency objective ({', '.join(latency)}) while inventory-api was slow"]
    return True, [f"{a} fired {t:.0f} s after inventory-api turned slow" for a, t in sorted(hits.items(), key=lambda kv: kv[1])]


# --- traffic ----------------------------------------------------------------------------------------------------

class Shopper:
    """Steady customer traffic: one order a second, two stock lookups a second, each request in its own thread so a
    slow failing order does not hold the next one back."""

    def __init__(self, orders, inventory, order_rate=1.0, lookup_rate=2.0):
        self.orders, self.inventory = orders, inventory
        self.order_rate, self.lookup_rate = order_rate, lookup_rate
        self.lock = threading.Lock()
        self.counts = {"total": 0, "failed": 0, "failed_by": {"orders-api": 0, "inventory-api": 0}}
        self.stop_event = threading.Event()
        self.threads = []
        self.n = 0

    def _count(self, service, status):
        with self.lock:
            self.counts["total"] += 1
            if status >= 500:
                self.counts["failed"] += 1
                self.counts["failed_by"][service] = self.counts["failed_by"].get(service, 0) + 1

    def _one(self, service, method, url, body=None):
        try:
            status, _ = http(method, url, body, timeout=30)
        except OSError:
            status = 599
        self._count(service, status)

    def _loop(self, rate, make):
        while not self.stop_event.wait(1.0 / rate):
            self.n += 1
            threading.Thread(target=self._one, args=make(self.n), daemon=True).start()

    def start(self):
        def order(n):
            return ("orders-api", "POST", f"{self.orders}/api/v1/orders",
                    {"product_id": f"PROD-{n % 20 + 1:03d}", "quantity": 1})

        def lookup(n):
            return ("inventory-api", "GET", f"{self.inventory}/api/v1/products/PROD-{n % 20 + 1:03d}", None)
        for rate, make in ((self.order_rate, order), (self.lookup_rate, lookup)):
            t = threading.Thread(target=self._loop, args=(rate, make), daemon=True)
            t.start()
            self.threads.append(t)
        return self

    def snapshot(self):
        with self.lock:
            return {**self.counts, "failed_by": dict(self.counts["failed_by"])}

    def stop(self):
        self.stop_event.set()


def set_fault(inventory, error_rate):
    if error_rate:
        status, _ = http("POST", f"{inventory}/admin/faults", {"enabled": True, "error_rate": error_rate})
    else:
        status, _ = http("DELETE", f"{inventory}/admin/faults")
    if status != 200:
        raise RuntimeError(f"inventory-api /admin/faults answered {status}")


def judge_history(samples, long_seconds, scrape_seconds):
    """A burn-rate window that is not full yet makes a short blip look bigger: refuse to judge until it is."""
    needed = int(long_seconds / scrape_seconds * 0.9)
    if samples < needed:
        missing = int((needed - samples) * scrape_seconds) + scrape_seconds
        return (f"Prometheus holds only about {int(samples * scrape_seconds)} s of samples, less than the "
                f"{int(long_seconds)} s fast-burn window: wait about {missing} s (with traffic running) and run again")
    return None


def window_held(prom, job, seconds, interval):
    """About how many seconds of the last `seconds` Prometheus holds samples for (from the job's `up` series)."""
    res = prom_query(prom, f'count_over_time(up{{job="{job}"}}[{int(seconds)}s])')
    return (int(float(res[0]["value"][1])) if res else 0) * interval


def errors_in_window(prom, slos, seconds):
    """Errors all objectives counted over the last `seconds` (error objectives only)."""
    total = 0.0
    for slo in slos:
        if "errors" in slo:
            res = prom_query(prom, f'sum(increase({slo["errors"]}[{int(seconds)}s]))')
            total += float(res[0]["value"][1]) if res else 0.0
    return total


def judge_clean_window(earlier_errors, long_seconds):
    """A fast-burn long window that still holds an earlier fault test is not quiet, only not firing: a blip on top of it
    pages, and a fault pages sooner. Refuse until the window has rolled past the earlier errors."""
    if earlier_errors >= 1:
        return (f"the objectives' {int(long_seconds)} s fast-burn window still holds about {earlier_errors:.0f} errors "
                f"from an earlier fault test: wait up to {int(long_seconds)} s (with traffic running) and run again")
    return None


def wait_clean(errors, limit, every=10, clock=RealClock):
    """Wait until `errors()` (errors in the fast-burn window) is below 1; seconds waited, or None after `limit`."""
    begin = clock.now()
    while errors() >= 1:
        if clock.now() - begin >= limit:
            return None
        clock.sleep(every)
    return round(clock.now() - begin)


def history_problem(args):
    try:
        spec = burn_rules().load_spec(Path(args.repo).expanduser() / "observability" / "slo.toml")
    except Exception:
        return None
    fast = burn_rules().alert_plan(spec["slo"][0], spec)[0]
    job = spec["slo"][0]["service"]
    res = prom_query(args.prometheus, f'count_over_time(up{{job="{job}"}}[{int(fast["long_seconds"])}s])')
    samples = int(float(res[0]["value"][1])) if res else 0
    return (judge_history(samples, fast["long_seconds"], spec["scrape_interval_seconds"])
            or judge_clean_window(errors_in_window(args.prometheus, spec["slo"], fast["long_seconds"]),
                                  fast["long_seconds"]))


def preflight(args):
    short = history_problem(args)
    if short:
        return short
    rules = fast_page_rules(prom_rule_groups(args.prometheus))
    if not rules:
        return "Prometheus has no fast-burn page rule (severity=page, burn=fast): load the generated rules"
    busy = [a["labels"]["alertname"] for a in prom_alerts(args.prometheus) if a["state"] == "firing" and is_fast_page(a)]
    if busy:
        return f"already firing: {', '.join(busy)}. Wait until it resolves (about the long window) and run again"
    return None


def run_blip(args):
    problem = preflight(args)
    if problem:
        return report("a 10-second blip does not page", False, [problem])
    spec = burn_rules().load_spec(Path(args.repo).expanduser() / "observability" / "slo.toml")
    plan = burn_rules().alert_plan(spec["slo"][0], spec)
    fast_plan = next(a for a in plan if a["burn"] == "fast")
    slow_plan = next(a for a in plan if a["burn"] == "slow")
    record = burn_rules().ratio_name(fast_plan["short_seconds"])
    interval = spec["scrape_interval_seconds"]
    shopper = Shopper(args.orders, args.inventory).start()
    other = {}

    def fetch():
        alerts = prom_alerts(args.prometheus)
        for a in alerts:
            if a["state"] == "firing" and a["labels"].get("severity") == "page" and not is_fast_page(a):
                other[a["labels"]["alertname"]] = a["labels"]
        return alerts
    try:
        print(f"  traffic for {args.warmup} s, then every inventory call fails for {args.blip} s ...", flush=True)
        time.sleep(args.warmup)
        before = shopper.snapshot()
        held = window_held(args.prometheus, spec["slo"][0]["service"], slow_plan["long_seconds"], interval)
        earlier = errors_in_window(args.prometheus, spec["slo"], slow_plan["long_seconds"])
        set_fault(args.inventory, 1.0)
        fault_start, fault_wall = time.monotonic(), time.time()
        try:
            polled = watch_pages(fetch, seconds=args.blip, every=interval, start=fault_start)
        finally:
            set_fault(args.inventory, 0)
        time.sleep(10)  # failing orders still retrying when the blip ended
        after = shopper.snapshot()
        print(f"  blip over; watching alerts for {args.watch} s ...", flush=True)
        polled.update({k: v for k, v in watch_pages(fetch, seconds=args.watch, every=interval,
                                                     start=fault_start).items() if k not in polled})
        time.sleep(interval)  # let the last evaluation land in the stored series
        span = time.time() - fault_wall
        fast, hist_other = pages_from_history(prom_alert_history(args.prometheus, span + interval), fault_wall)
        evaluations = prom_evaluations(args.prometheus, record, span)
        failed = after["failed"] - before["failed"]
        total = shopper.snapshot()["total"]
        caused = {k: after["failed_by"][k] - before["failed_by"].get(k, 0) for k in after["failed_by"]}
        seen = fetch_seen(args.prometheus, args.repo, time.monotonic() - fault_start + 15)
    finally:
        shopper.stop()
        set_fault(args.inventory, 0)
    fired = {**polled, **{k: v for k, v in fast.items() if v <= polled.get(k, v)}}
    other.update(hist_other)
    gap = judge_coverage(evaluations, span, interval)
    slow_ok, slow_notes = judge_other_pages(other, held, slow_plan["long_seconds"], earlier)
    ok, notes = judge_blip(fired, failed, total, evaluations=evaluations, seconds=span)
    if gap and not fired:
        ok = False
        notes.append(gap)
    ok, notes = ok and slow_ok, notes + slow_notes
    if seen:
        seen_ok, seen_notes = judge_seen(*seen, caused=caused)
        ok, notes = ok and seen_ok, notes + seen_notes
    return report(f"a {args.blip}-second blip does not page", ok, notes)


def run_fire(args):
    problem = preflight(args)
    if problem:
        return report("a real fault pages within the window", False, [problem])
    shopper = Shopper(args.orders, args.inventory).start()
    try:
        print(f"  traffic for {args.warmup} s, then {args.error_rate:.0%} of inventory calls fail ...", flush=True)
        time.sleep(args.warmup)
        before = shopper.snapshot()
        set_fault(args.inventory, args.error_rate)
        fault_start = time.monotonic()
        expected = set(fast_page_rules(prom_rule_groups(args.prometheus)))
        fired = watch_pages(lambda: prom_alerts(args.prometheus), seconds=args.within, every=5, expect=expected)
        delivered = set()
        if fired:
            end = time.monotonic() + 30
            while time.monotonic() < end and not (delivered & set(fired)):
                delivered = am_alert_names(args.alertmanager)
                time.sleep(2)
        snap = shopper.snapshot()
        seen = fetch_seen(args.prometheus, args.repo, time.monotonic() - fault_start + 15)
    finally:
        shopper.stop()
        set_fault(args.inventory, 0)
    ok, notes = judge_fire(fired, args.within, delivered, snap["failed"], snap["total"])
    if seen:
        caused = {k: snap["failed_by"][k] - before["failed_by"].get(k, 0) for k in snap["failed_by"]}
        seen_ok, seen_notes = judge_seen(*seen, caused=caused)
        ok, notes = ok and seen_ok, notes + seen_notes
    notes.append("fault removed; the alert resolves once the short window is clean again")
    return report(f"a real fault ({args.error_rate:.0%} of inventory calls fail) pages within {args.within} s", ok,
                  notes)


def run_yourcall(args):
    try:
        spec = burn_rules().load_spec(Path(args.repo).expanduser() / "observability" / "slo.toml")
    except Exception as exc:
        return report("a latency objective pages when inventory-api is slow", False, [f"slo.toml: {exc}"])
    if not any("good" in s for s in spec["slo"]):
        return report("a latency objective pages when inventory-api is slow", *judge_yourcall(spec["slo"], {}, {}))
    problem = preflight(args)
    if problem:
        return report("a latency objective pages when inventory-api is slow", False, [problem])
    shopper = Shopper(args.orders, args.inventory).start()
    names = {}
    try:
        print(f"  traffic for {args.warmup} s, then inventory-api answers {args.latency_ms} ms late (no errors) ...",
              flush=True)
        time.sleep(args.warmup)
        status, _ = http("POST", f"{args.inventory}/admin/faults", {"enabled": True, "latency_ms": args.latency_ms})
        if status != 200:
            raise RuntimeError(f"inventory-api /admin/faults answered {status}")
        start = time.monotonic()

        def fetch():
            alerts = prom_alerts(args.prometheus)
            for a in alerts:
                names[a["labels"]["alertname"]] = a["labels"].get("slo")
            return alerts
        fired = watch_pages(fetch, seconds=args.within, every=5, stop_on_first=True, start=start)
        snap = shopper.snapshot()
    finally:
        shopper.stop()
        set_fault(args.inventory, 0)
    ok, notes = judge_yourcall(spec["slo"], fired, names)
    notes.insert(0, f"traffic during the test: {snap['total']} requests, {snap['failed']} failed")
    return report(f"a latency objective pages when inventory-api answers {args.latency_ms} ms late", ok, notes)


def run_metrics(args):
    try:
        up, found = fetch_metrics(args.prometheus)
    except (RuntimeError, OSError) as exc:
        return report("both services measured", False, [f"cannot ask Prometheus at {args.prometheus}: {exc}"])
    ok, notes = judge_metrics(up, found)
    return report("both services measured", ok, notes)


def run_traffic(args):
    shopper = Shopper(args.orders, args.inventory).start()
    print(f"traffic to {args.orders} and {args.inventory} for {args.seconds} s (Ctrl-C stops it)", flush=True)
    try:
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            time.sleep(min(60, max(0.0, end - time.monotonic())))
            snap = shopper.snapshot()
            print(f"  {snap['total']} requests, {snap['failed']} failed", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        shopper.stop()
    return 0


def main(argv=None):
    env = os.environ.get
    p = argparse.ArgumentParser(description="M9 outcome checker")
    p.add_argument("mode", choices=["draft", "slo", "metrics", "blip", "fire", "all", "traffic", "yourcall"])
    p.add_argument("--repo", default=".")
    p.add_argument("--file")
    p.add_argument("--prometheus", default=f"http://127.0.0.1:{env('PROMETHEUS_PORT', '9090')}")
    p.add_argument("--alertmanager", default=f"http://127.0.0.1:{env('ALERTMANAGER_PORT', '9093')}")
    p.add_argument("--orders", default=f"http://127.0.0.1:{env('ORDERS_API_PORT', '8080')}")
    p.add_argument("--inventory", default=f"http://127.0.0.1:{env('INVENTORY_API_PORT', '8081')}")
    p.add_argument("--error-rate", type=float, default=0.7)
    p.add_argument("--within", type=int, default=300, help="seconds; the lab's fast-burn long window is 300")
    p.add_argument("--warmup", type=int, default=60)
    p.add_argument("--blip", type=int, default=10)
    p.add_argument("--watch", type=int, default=90)
    p.add_argument("--seconds", type=int, default=1800, help="traffic: how long")
    p.add_argument("--latency-ms", type=int, default=3000, help="yourcall: inventory-api's added delay")
    args = p.parse_args(argv)
    repo = Path(args.repo).expanduser()
    if args.mode == "draft":
        if not args.file:
            p.error("draft needs --file")
        ok = report("your draft objectives", *judge_draft(Path(args.file).expanduser(), repo))
        print(f"m9 draft: {'PASS' if ok else 'NOT yet'}")
        return 0 if ok else 1
    if args.mode == "traffic":
        return run_traffic(args)
    results = []
    try:
        if args.mode in ("slo", "all"):
            results.append(report("objectives tied to user actions and code; thresholds generated", *judge_slo(repo)))
        if args.mode in ("metrics", "all"):
            results.append(run_metrics(args))
        if args.mode in ("blip", "all"):
            results.append(run_blip(args))
        if args.mode == "all":
            spec = burn_rules().load_spec(repo / "observability" / "slo.toml")
            long_s = burn_rules().alert_plan(spec["slo"][0], spec)[0]["long_seconds"]
            print(f"  waiting for the blip's errors to leave the {int(long_s)} s fast-burn window ...", flush=True)
            waited = wait_clean(lambda: errors_in_window(args.prometheus, spec["slo"], long_s), limit=long_s + 30)
            if waited is not None:
                print(f"  window clean after {waited} s", flush=True)
        if args.mode in ("fire", "all"):
            results.append(run_fire(args))
        if args.mode == "yourcall":
            results.append(report("objectives tied to user actions and code; thresholds generated", *judge_slo(repo)))
            results.append(run_yourcall(args))
    except (RuntimeError, OSError) as exc:
        results.append(report(args.mode, False, [f"could not reach the stack: {exc}"]))
    ok = all(results)
    print(f"m9 {args.mode}: {'PASS' if ok else 'NOT yet'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

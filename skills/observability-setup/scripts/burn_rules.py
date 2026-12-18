#!/usr/bin/env python3
"""burn_rules.py: multi-window burn-rate alerts from a service level objective file, by arithmetic, not by guess.

Why a script: an alert threshold is a number with exactly one right value once the objective is chosen
(burn factor x error budget). A model asked to write the rule by hand writes a plausible number instead
(5%, 1%, "for 5m"), and nothing on a dashboard shows that it is invented. So the person chooses the objective
and the user action it protects; this script does the arithmetic; Prometheus evaluates the result.

    burn_rules.py generate observability/slo.toml --out observability/prometheus/rules/slo.yml
    burn_rules.py check    observability/slo.toml observability/prometheus/rules/slo.yml
    burn_rules.py explain  observability/slo.toml [--error-rate 0.42]

The four alerts per objective follow the multi-window, multi-burn-rate table in Google's SRE Workbook
(chapter "Alerting on SLOs"), for a 30-day period:

    severity  burn   long window  short window  factor  budget spent in the long window
    page      fast   1h           5m            14.4    2%
    page      slow   6h           30m           6       5%
    ticket    -      1d           2h            3       10%
    ticket    -      3d           6h            1       10%

A queue has a fifth alert, only for an objective that states `max_age_seconds` (the longest a job may wait, taken
from the objective, e.g. "99% of deliveries leave within 60 s") and `age` (the gauge of the oldest waiting item's age):

    page      backlog  age > max_age_seconds for the fast-burn short window   (a stopped worker: the age only grows)
    page      backlog  the age gauge is absent for that window               (the process that exports it is gone)

`time_scale` divides every window (12 turns 1h into 5m) so a lab can watch an alert fire in minutes. It is a
LAB setting: in production it is 1. The rules file says which scale made it.

Exit codes: 0 done (check: the rules match), 1 check found a difference, 2 the spec was refused.
Standard library only (Python 3.11+, for tomllib).
"""
import argparse
import sys
import tomllib
from pathlib import Path

# (severity, burn, long window seconds, short window seconds, factor) for a 30-day period
TABLE = [
    ("page", "fast", 3600, 300, 14.4),
    ("page", "slow", 6 * 3600, 30 * 60, 6.0),
    ("ticket", "day", 24 * 3600, 2 * 3600, 3.0),
    ("ticket", "days", 3 * 24 * 3600, 6 * 3600, 1.0),
]
REQUIRED = ["name", "service", "user_action", "code_path", "objective", "total", "why"]
MIN_SAMPLES = 4  # a rate window should hold at least this many scrapes


class SpecError(ValueError):
    pass


def fmt_duration(seconds):
    """Prometheus duration: 25s, 2m30s, 5m, 2h, 1d."""
    seconds = int(round(seconds))
    out = ""
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if seconds >= size:
            n, seconds = divmod(seconds, size)
            out += f"{n}{unit}"
    return out or "0s"


def camel(name):
    return "".join(part.capitalize() for part in name.replace("_", "-").split("-") if part)


def load_spec_text(text):
    try:
        spec = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SpecError(f"not valid TOML: {exc}") from None
    period = spec.get("period_days", 30)
    scale = spec.get("time_scale", 1)
    scrape = spec.get("scrape_interval_seconds", 15)
    if period != 30:
        raise SpecError("period_days: the burn-rate table is written for 30 days; use 30")
    if not isinstance(scale, int) or scale < 1:
        raise SpecError("time_scale: a whole number, 1 in production")
    if not isinstance(scrape, int) or scrape < 1:
        raise SpecError("scrape_interval_seconds: a whole number of seconds")
    slos = spec.get("slo") or []
    if not slos:
        raise SpecError("no [[slo]] entries")
    names = set()
    for i, slo in enumerate(slos):
        label = slo.get("name", f"slo #{i + 1}")
        for key in REQUIRED:
            if not str(slo.get(key, "")).strip():
                raise SpecError(f"{label}: {key} is missing. Every objective names the user action it protects "
                                f"(user_action), the code that serves it (code_path) and why the target is what it is")
        if slo["name"] in names:
            raise SpecError(f"{label}: duplicate name")
        names.add(slo["name"])
        obj = slo["objective"]
        if not isinstance(obj, (int, float)) or not 0.9 <= obj < 1.0:
            raise SpecError(f"{label}: objective {obj} is outside 0.9 to 0.9999 (1.0 leaves no error budget)")
        if obj > 0.9999:
            raise SpecError(f"{label}: objective {obj} is above 0.9999; nothing here can measure it")
        if ("age" in slo) != ("max_age_seconds" in slo):
            raise SpecError(f"{label}: age (the selector of the oldest-item-age gauge) and max_age_seconds (the longest "
                            f"a job may wait, from the objective) go together: give both or neither")
        if "max_age_seconds" in slo:
            m = slo["max_age_seconds"]
            if isinstance(m, bool) or not isinstance(m, (int, float)) or m <= 0:
                raise SpecError(f"{label}: max_age_seconds must be a positive number of seconds")
            if not str(slo["age"]).strip():
                raise SpecError(f"{label}: age is empty")
        if ("errors" in slo) == ("good" in slo):
            raise SpecError(f"{label}: give errors or good (one of them): errors counts failed events, good counts "
                            f"events that met the objective (a latency bucket)")
        for key in ("total", "errors", "good", "age"):
            if key not in slo:
                continue
            sel = slo[key]
            if "[" in sel or "rate(" in sel:
                raise SpecError(f"{label}: {key} must be a plain selector such as "
                                f"metric{{label=\"value\"}}; the script adds rate() and the windows")
    shortest = min(row[3] for row in TABLE) / scale
    if shortest < MIN_SAMPLES * scrape:
        raise SpecError(f"time_scale {scale} makes the shortest window {fmt_duration(shortest)}, fewer than "
                        f"{MIN_SAMPLES} scrapes at a {scrape}s scrape interval: lower time_scale")
    spec["period_days"], spec["time_scale"], spec["scrape_interval_seconds"] = period, scale, scrape
    return spec


def load_spec(path):
    return load_spec_text(Path(path).read_text())


def alert_plan(slo, spec):
    budget = 1.0 - slo["objective"]
    scale = spec["time_scale"]
    period_s = spec["period_days"] * 86400
    plan = []
    for severity, burn, long_s, short_s, factor in TABLE:
        plan.append({
            "severity": severity, "burn": burn, "factor": factor,
            "threshold": round(factor * budget, 10),
            "long_seconds": long_s / scale, "short_seconds": short_s / scale,
            "prod_long": fmt_duration(long_s), "prod_short": fmt_duration(short_s),
            "budget_spent": factor * long_s / period_s,
        })
    return plan


def seconds_to_fire(alert, error_rate):
    """From a clean start, at a steady error rate, when do both windows cross the threshold? None: never."""
    if error_rate <= alert["threshold"]:
        return None
    return alert["threshold"] / error_rate * max(alert["long_seconds"], alert["short_seconds"])


def num(x):
    return f"{x:.10f}".rstrip("0").rstrip(".")


def ratio_name(seconds):
    return f"slo:error_ratio:rate{fmt_duration(seconds)}"


def ratio_expr(slo, d):
    """The error ratio over window d: failed / total, or 1 - good / total."""
    if "good" in slo:
        return f"1 - (sum(rate({slo['good']}[{d}])) / sum(rate({slo['total']}[{d}])))"
    return f"(sum(rate({slo['errors']}[{d}])) or vector(0)) / sum(rate({slo['total']}[{d}]))"


def render_rules(spec, source):
    scale = spec["time_scale"]
    lines = [
        f"# GENERATED by burn_rules.py from {source}. Do not edit: change the objective there and generate again.",
        "# Thresholds are factor x error budget (Google SRE Workbook, multi-window, multi-burn-rate alerts).",
    ]
    if scale != 1:
        lines.append(f"# LAB TIME SCALE {scale}: every window is {scale} times shorter than in production "
                     f"(1h becomes {fmt_duration(3600 / scale)}). Set time_scale = 1 for real use.")
    lines.append("groups:")
    for slo in spec["slo"]:
        plan = alert_plan(slo, spec)
        windows = sorted({w for a in plan for w in (a["long_seconds"], a["short_seconds"])})
        lines += [f"  - name: slo-{slo['name']}", f"    interval: {spec['scrape_interval_seconds']}s", "    rules:"]
        for w in windows:
            d = fmt_duration(w)
            lines += [
                f"      - record: {ratio_name(w)}",
                f"        expr: {ratio_expr(slo, d)}",
                "        labels:",
                f"          slo: {slo['name']}",
                f"          service: {slo['service']}",
            ]
        for a in plan:
            suffix = {"fast": "FastBurn", "slow": "SlowBurn", "day": "BudgetBurn1d", "days": "BudgetBurn3d"}[a["burn"]]
            sel = f'{{slo="{slo["name"]}"}}'
            lw, sw = fmt_duration(a["long_seconds"]), fmt_duration(a["short_seconds"])
            thr = num(a["threshold"])
            lines += [
                f"      - alert: {camel(slo['name'])}{suffix}",
                f"        # {a['factor']:g} x {num(1 - slo['objective'])} budget = {thr}; "
                f"{a['budget_spent']:.0%} of a {spec['period_days']}-day budget in {a['prod_long']}",
                f"        expr: {ratio_name(a['long_seconds'])}{sel} > {thr} and {ratio_name(a['short_seconds'])}{sel} > {thr}",
                "        labels:",
                f"          severity: {a['severity']}",
                f"          burn: {a['burn']}",
                f"          slo: {slo['name']}",
                f"          service: {slo['service']}",
                "        annotations:",
                f"          summary: \"{slo['name']}: error budget burning {a['factor']:g}x too fast "
                f"({lw} and {sw} error ratio above {thr})\"",
                f"          user_action: \"{slo['user_action']}\"",
                f"          code_path: \"{slo['code_path']}\"",
                f"          objective: \"{num(slo['objective'])} over {spec['period_days']} days\"",
                f"          windows: \"{a['prod_long']} and {a['prod_short']} in production; {lw} and {sw} at lab time "
                f"scale {scale}\"",
            ]
        if "age" in slo:
            hold = fmt_duration(TABLE[0][3] / scale)  # the fast-burn short window
            limit = num(slo["max_age_seconds"])
            base = camel(slo["name"])
            common = [
                "        labels:",
                "          severity: page",
                "          burn: backlog",
                f"          slo: {slo['name']}",
                f"          service: {slo['service']}",
            ]
            notes = [
                f"          user_action: \"{slo['user_action']}\"",
                f"          code_path: \"{slo['code_path']}\"",
                f"          objective: \"no job waits longer than {limit}s\"",
            ]
            lines += [
                f"      - alert: {base}BacklogStale",
                f"        # the oldest waiting item is older than {limit}s (max_age_seconds) for {hold}: the consumer is stopped or stuck",
                f"        expr: max({slo['age']}) > {limit}",
                f"        for: {hold}",
                *common,
                "        annotations:",
                f"          summary: \"{slo['name']}: the oldest waiting item is older than {limit}s\"",
                *notes,
                f"      - alert: {base}BacklogUnmeasured",
                f"        # nothing exports the age gauge for {hold}: the backlog is not being measured",
                f"        expr: absent({slo['age']})",
                f"        for: {hold}",
                *common,
                "        annotations:",
                f"          summary: \"{slo['name']}: the backlog age is not exported\"",
                *notes,
            ]
    return "\n".join(lines) + "\n"


def explain(spec, error_rate=None):
    out = [f"period {spec['period_days']} days, time scale {spec['time_scale']}"
           + (" (LAB: windows shortened)" if spec["time_scale"] != 1 else "")]
    for slo in spec["slo"]:
        budget = 1 - slo["objective"]
        out.append("")
        out.append(f"{slo['name']} ({slo['service']}): objective {slo['objective']:.2%}, "
                   f"error budget {budget:.2%} of requests")
        out.append(f"  protects: {slo['user_action']}")
        out.append(f"  code:     {slo['code_path']}")
        out.append("  severity burn  factor  threshold  windows here  in production  budget spent in long window")
        for a in alert_plan(slo, spec):
            win = f"{fmt_duration(a['long_seconds'])} / {fmt_duration(a['short_seconds'])}"
            prod = f"{a['prod_long']} / {a['prod_short']}"
            line = (f"  {a['severity']:<8} {a['burn']:<5} {a['factor']:>6g}  {a['threshold']:>9.2%}  {win:<12}  "
                    f"{prod:<13}  {a['budget_spent']:.0%}")
            out.append(line)
        if "age" in slo:
            hold = fmt_duration(TABLE[0][3] / spec["time_scale"])
            out.append(f"  backlog: page when the oldest waiting item is older than {num(slo['max_age_seconds'])}s "
                       f"for {hold} (max_age_seconds), or when the age gauge is absent for {hold}")
        if error_rate is not None:
            fast = alert_plan(slo, spec)[0]
            t = seconds_to_fire(fast, error_rate)
            if t is None:
                out.append(f"  at {error_rate:.1%} errors the fast-burn page never fires (threshold "
                           f"{fast['threshold']:.1%})")
            else:
                out.append(f"  at {error_rate:.1%} errors the fast-burn page fires after about {t:.0f} s of errors "
                           f"(from a clean window; add up to one scrape and one evaluation interval)")
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description="multi-window burn-rate alerts from slo.toml")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("spec")
    g.add_argument("--out")
    c = sub.add_parser("check")
    c.add_argument("spec")
    c.add_argument("rules")
    e = sub.add_parser("explain")
    e.add_argument("spec")
    e.add_argument("--error-rate", type=float)
    args = p.parse_args(argv)
    try:
        spec = load_spec(args.spec)
    except (SpecError, OSError) as exc:
        print(f"burn_rules: refused: {exc}", file=sys.stderr)
        return 2
    source = Path(args.spec).as_posix()
    if args.cmd == "generate":
        text = render_rules(spec, source=Path(args.spec).name)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text)
            print(f"wrote {args.out}: {len(spec['slo'])} objectives, "
                  f"{sum(4 + 2 * ('age' in s) for s in spec['slo'])} alerts")
        else:
            sys.stdout.write(text)
        return 0
    if args.cmd == "check":
        want = render_rules(spec, source=Path(args.spec).name)
        try:
            have = Path(args.rules).read_text()
        except OSError as exc:
            print(f"burn_rules: cannot read {args.rules}: {exc}")
            return 1
        if have == want:
            print(f"{args.rules} is what {source} generates")
            return 0
        print(f"{args.rules} is not what {source} generates (hand-edited, or the spec changed): "
              f"run generate again")
        for i, (a, b) in enumerate(zip(have.splitlines(), want.splitlines()), 1):
            if a != b:
                print(f"  first difference, line {i}:\n    have: {a.strip()}\n    want: {b.strip()}")
                break
        return 1
    print(explain(spec, args.error_rate))
    return 0


if __name__ == "__main__":
    sys.exit(main())

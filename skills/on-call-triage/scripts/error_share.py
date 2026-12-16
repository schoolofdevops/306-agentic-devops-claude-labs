#!/usr/bin/env python3
"""error_share.py - the arithmetic of a triage, so nobody does it in their head.

    error_share.py EVIDENCE_DIR [--json]

Reads the two /metrics scrapes that collect.sh saved (<service>.t0.prom and
<service>.t1.prom) and window.json, and for each service prints:

- requests in the window and requests per second
- 5xx responses in the window, and their share of all requests (percent)
- the same per path and status
- for orders-api, retries towards inventory-api in the window

The numbers are DELTAS between the two scrapes. The counters themselves count
since the process started, so dividing them gives the error share of the whole
day, not of the incident. Probe paths (/healthz, /readyz, /metrics) are left out:
they are the platform asking, not shoppers.

It refuses ("unusable") rather than guess: a missing scrape, a counter that went
down (the process restarted between scrapes), or no traffic in the window.
Exit code: 0 when every service was measured, 1 when any service is unusable.
"""
import json
import re
import sys
from pathlib import Path

SERVICES = {
    "orders-api": "orders_api_requests_total",
    "inventory-api": "inventory_api_requests_total",
}
RETRIES = {"orders-api": "orders_api_upstream_retries_total"}
PROBE_PATHS = {"/healthz", "/readyz", "/metrics"}
LINE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+([0-9.eE+-]+|NaN)$')
LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def parse(text):
    """Prometheus text format -> {(name, frozenset(labels)): value}."""
    series = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = LINE.match(line)
        if not m:
            continue
        labels = frozenset(LABEL.findall(m.group(2) or ""))
        series[(m.group(1), labels)] = float(m.group(3))
    return series


def unusable(reason):
    return {"status": "unusable", "reason": reason, "requests": None, "errors_5xx": None,
            "error_share_pct": None, "requests_per_second": None, "by_path": [], "upstream_retries": None}


def analyse_service(evidence, service):
    evidence = Path(evidence)
    counter = SERVICES[service]
    try:
        seconds = float(json.loads((evidence / "window.json").read_text())["seconds"])
        t0 = parse((evidence / f"{service}.t0.prom").read_text())
        t1 = parse((evidence / f"{service}.t1.prom").read_text())
    except (OSError, ValueError, KeyError) as exc:
        return unusable(f"cannot read the evidence: {exc}")
    if not any(name == counter for name, _ in t0) or not any(name == counter for name, _ in t1):
        return unusable(f"{counter} is missing from a scrape (the service did not answer /metrics)")

    by_path, total, errors = [], 0, 0
    for (name, labels), v1 in sorted(t1.items(), key=lambda kv: sorted(kv[0][1])):
        if name != counter:
            continue
        lab = dict(labels)
        if lab.get("path") in PROBE_PATHS:
            continue
        delta = v1 - t0.get((name, labels), 0.0)
        if delta < 0:
            return unusable(f"{counter} went down between the scrapes (process restarted?)")
        if delta == 0:
            continue
        count = int(round(delta))
        by_path.append({"method": lab.get("method"), "path": lab.get("path"), "status": lab.get("status"), "count": count})
        total += count
        if str(lab.get("status", "")).startswith("5"):
            errors += count
    for (name, labels), v0 in t0.items():
        if name == counter and (name, labels) not in t1:
            return unusable(f"a {counter} series disappeared between the scrapes (process restarted?)")

    retries = None
    if service in RETRIES:
        key = (RETRIES[service], frozenset())
        if key in t0 and key in t1:
            retries = int(round(t1[key] - t0[key]))

    if total == 0:
        result = unusable("no shopper traffic in the window: an error share of 0 would be a guess")
        result["upstream_retries"] = retries
        return result
    return {
        "status": "measured",
        "reason": None,
        "requests": total,
        "errors_5xx": errors,
        "error_share_pct": round(100.0 * errors / total, 1),
        "requests_per_second": round(total / seconds, 2),
        "by_path": by_path,
        "upstream_retries": retries,
    }


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 1
    evidence = Path(argv[0])
    window = {}
    try:
        window = json.loads((evidence / "window.json").read_text())
    except (OSError, ValueError):
        pass
    results = {s: analyse_service(evidence, s) for s in SERVICES}
    if "--json" in argv:
        print(json.dumps({"window": window, "services": results}, indent=2))
    else:
        print(f"window: {window.get('t0', '?')} -> {window.get('t1', '?')} ({window.get('seconds', '?')} s)")
        for s, r in results.items():
            if r["status"] != "measured":
                print(f"{s}: UNUSABLE - {r['reason']}")
                continue
            line = (f"{s}: {r['requests']} requests ({r['requests_per_second']}/s), "
                    f"{r['errors_5xx']} were 5xx = {r['error_share_pct']}% errors in the window")
            if r["upstream_retries"] is not None:
                line += f"; {r['upstream_retries']} retries to inventory-api"
            print(line)
            for p in r["by_path"]:
                print(f"    {p['method']:<6} {p['path']:<40} {p['status']}  x{p['count']}")
    return 0 if all(r["status"] == "measured" for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

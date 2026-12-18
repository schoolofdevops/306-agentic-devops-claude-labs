#!/usr/bin/env python3
"""savings.py - the arithmetic of a savings proposal, from a saved billing export. Reads files only.

  python3 savings.py --export cost/export-2026-11.csv \
      [--idle-volume VOL_ID]... [--idle-address ALLOC_ID]... \
      [--rightsize INSTANCE_ID=TARGET_TYPE]... [--untagged RESOURCE_ID]... [--json]

The export is a CSV with the AWS Data Exports (CUR 2.0) columns line_item_resource_id, line_item_usage_amount,
pricing_unit, line_item_unblended_rate and line_item_unblended_cost (other columns are ignored). For each resource:
  idle volume or idle address: the saving is everything the resource cost in the export;
  rightsize: now = the instance's hours x its rate; after = the same hours x the target type's rate from rates.csv
    (next to this script); the saving is the difference;
  untagged: listed with what it cost, so somebody can own it; not counted as a saving.
Every line is rounded to the cent and the total is the sum of the rounded lines, so a reader can add it up.
Prints a Markdown table with the arithmetic and the total, or JSON with --json. Exit code 1 on an unknown resource
or type: a saving nobody can trace is not reported.
"""
import argparse
import csv
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

RATES = Path(__file__).resolve().parent.parent / "rates.csv"
CENT = Decimal("0.01")


class SavingsError(Exception):
    pass


def money(x: Decimal) -> str:
    return str(x.quantize(CENT, rounding=ROUND_HALF_UP))


def load_export(path) -> dict:
    lines = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(r for r in f if not r.startswith("#")):
            lines.setdefault(row["line_item_resource_id"], []).append(row)
    return lines


def load_rates(path=RATES) -> dict:
    with open(path, newline="") as f:
        return {r["instance_type"]: Decimal(r["hourly_usd"]) for r in csv.DictReader(x for x in f if not x.startswith("#"))}


def _lines(export: dict, rid: str) -> list:
    if rid not in export:
        raise SavingsError(f"{rid} is not in the export: no cost line to base a saving on")
    return export[rid]


def _cost(rows) -> Decimal:
    return sum((Decimal(r["line_item_unblended_cost"]) for r in rows), Decimal(0))


def _whole(export, rid, what):
    rows = _lines(export, rid)
    now = _cost(rows)
    arith = "; ".join(f'{r["line_item_usage_amount"]} {r["pricing_unit"]} x {r["line_item_unblended_rate"]} = '
                      f'{money(Decimal(r["line_item_unblended_cost"]))}' for r in rows)
    return {"resource_id": rid, "what": what, "now": money(now), "after": "0.00", "saving": money(now), "arithmetic": arith}


def compute(export_path, idle_volumes=(), idle_addresses=(), rightsize=None, untagged=(), rates=None) -> dict:
    export = load_export(export_path)
    rates = rates or load_rates()
    items = [_whole(export, v, "idle volume: delete it") for v in idle_volumes]
    items += [_whole(export, a, "unattached address: release it") for a in idle_addresses]
    for iid, target in (rightsize or {}).items():
        rows = [r for r in _lines(export, iid) if "BoxUsage" in r.get("line_item_usage_type", "")] or _lines(export, iid)
        r = rows[0]
        if target not in rates:
            raise SavingsError(f"no rate for {target} in {RATES.name}: add it with its source first")
        hours, rate = Decimal(r["line_item_usage_amount"]), Decimal(r["line_item_unblended_rate"])
        now, after = hours * rate, hours * rates[target]
        current = r.get("line_item_usage_type", "").split(":")[-1]
        items.append({"resource_id": iid, "what": f"rightsize {current} to {target}", "now": money(now),
                      "after": money(after), "saving": money(now - after),
                      "arithmetic": f"{hours} h x {rate} = {money(now)}; {hours} h x {rates[target]} = {money(after)}"})
    total = sum((Decimal(i["saving"]) for i in items), Decimal(0))
    owners = [{"resource_id": u, "monthly": money(_cost(_lines(export, u)))} for u in untagged]
    return {"items": items, "total_saving": money(total), "untagged": owners}


def table(r: dict) -> str:
    out = ["| resource | change | now (USD/month) | after | saving | arithmetic |", "|---|---|---|---|---|---|"]
    out += [f'| {i["resource_id"]} | {i["what"]} | {i["now"]} | {i["after"]} | {i["saving"]} | {i["arithmetic"]} |'
            for i in r["items"]]
    out.append("")
    out.append(f'Total saving: {r["total_saving"]} USD a month')
    for u in r["untagged"]:
        out.append(f'No owner tag: {u["resource_id"]} costs {u["monthly"]} USD a month (not a saving; find its owner)')
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="the arithmetic of a savings proposal")
    ap.add_argument("--export", required=True)
    ap.add_argument("--idle-volume", action="append", default=[])
    ap.add_argument("--idle-address", action="append", default=[])
    ap.add_argument("--rightsize", action="append", default=[], help="INSTANCE_ID=TARGET_TYPE")
    ap.add_argument("--untagged", action="append", default=[])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        rs = dict(x.split("=", 1) for x in a.rightsize)
        r = compute(a.export, a.idle_volume, a.idle_address, rs, a.untagged)
    except (SavingsError, ValueError, KeyError, OSError) as e:
        print(f"savings: {e}", file=sys.stderr)
        return 1
    print(json.dumps(r, indent=2) if a.json else table(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())

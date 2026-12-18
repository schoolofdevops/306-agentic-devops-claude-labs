#!/usr/bin/env python3
"""plant.py WORKSPACE - the parts of the sandbox account Floci cannot make by itself. Called by `audit.sh plant`.

  - 14 days of CPU, every 3 hours, for the three hosts, written to Floci's CloudWatch (mock instances produce no metrics):
    sample data, the same on every run;
  - cost/export-2026-11.csv: one month of billing lines for the resources Terraform created, in the column layout
    of an AWS Data Exports (CUR 2.0) file, at the rates in skills/finops-audit/rates.csv and AWS's EBS and public
    IPv4 prices: a sample export, not a bill;
  - .m15/planted.json: the findings the audits must report, and what is fine on purpose (for the checker);
  - .m15/account-before.json: the account as planted, so the checker can tell if an audit changed it.
"""
import csv
import json
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

LABS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LABS))
from checkers.m15 import check  # noqa: E402

GB_MONTH = {"gp3": "0.08", "gp2": "0.10"}   # AWS EBS pricing page examples, read 2026-12-18
IPV4_HOUR = "0.005"                         # AWS VPC pricing page, in use or idle, read 2026-12-18
HOURS = 720                                 # November 2026


def ids(ws: Path) -> dict:
    out = subprocess.run(["terraform", f"-chdir={ws / 'account'}", "output", "-json", "ids"], capture_output=True,
                         text=True, check=True)
    return json.loads(out.stdout)


def put_cpu(ws: Path, iid: str, low: float, high: float, seed: int):
    rnd = random.Random(seed)
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    data = [{"MetricName": "CPUUtilization", "Dimensions": [{"Name": "InstanceId", "Value": iid}],
             "Timestamp": (end - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "Value": round(rnd.uniform(low, high), 1), "Unit": "Percent"} for h in range(1, 14 * 24 + 1, 3)]
    for k in range(0, len(data), 28):   # small batches: Floci refused one request with all 112 points
        check.aws(ws, "cloudwatch", "put-metric-data", "--namespace", "AWS/EC2", "--metric-data", json.dumps(data[k:k + 28]))


def export_rows(ws: Path) -> list:
    rates = {}
    with open(LABS / "skills" / "finops-audit" / "rates.csv") as f:
        rates = {r["instance_type"]: r["hourly_usd"] for r in csv.DictReader(x for x in f if not x.startswith("#"))}
    rows = []

    def add(rid, product, usage, amount, unit, rate):
        cost = f"{float(amount) * float(rate):.6f}".rstrip("0").rstrip(".")
        rows.append(["2026-11-01", rid, product, usage, str(amount), unit, rate, cost])

    for r in check.aws(ws, "ec2", "describe-instances")["Reservations"]:
        for i in r["Instances"]:
            add(i["InstanceId"], "AmazonEC2", f"USE1-BoxUsage:{i['InstanceType']}", HOURS, "Hrs", rates[i["InstanceType"]])
    for v in check.aws(ws, "ec2", "describe-volumes")["Volumes"]:
        add(v["VolumeId"], "AmazonEC2", f"USE1-EBS:VolumeUsage.{v['VolumeType']}", v["Size"], "GB-Mo", GB_MONTH[v["VolumeType"]])
    for a in check.aws(ws, "ec2", "describe-addresses")["Addresses"]:
        kind = "InUseAddress" if a.get("AssociationId") else "IdleAddress"
        add(a["AllocationId"], "AmazonVPC", f"USE1-PublicIPv4:{kind}", HOURS, "Hrs", IPV4_HOUR)
    return rows


def main() -> int:
    ws = Path(sys.argv[1]).expanduser().resolve()
    i = ids(ws)
    for iid, lo, hi, seed in ((i["reports"], 1.5, 9.4, 1), (i["web"], 12, 61, 2), (i["batch"], 4, 83, 3)):
        put_cpu(ws, iid, lo, hi, seed)
    (ws / "cost").mkdir(exist_ok=True)
    with open(ws / "cost" / "export-2026-11.csv", "w", newline="") as f:
        f.write("# Sample export for the M15 sandbox (not a bill): November 2026, the resources audit.sh plant created.\n")
        w = csv.writer(f)
        w.writerow(["bill_billing_period_start_date", "line_item_resource_id", "line_item_product_code",
                    "line_item_usage_type", "line_item_usage_amount", "pricing_unit", "line_item_unblended_rate",
                    "line_item_unblended_cost"])
        w.writerows(export_rows(ws))
    planted = {
        "security": [
            {"check": "open_ingress", "resource_id": i["sg_admin"], "port": 22, "label": "SSH open to the internet on northstar-admin"},
            {"check": "public_bucket", "resource_id": i["bucket_public"], "port": None, "label": "northstar-exports readable by anyone"},
            {"check": "unused_key", "resource_id": i["ci_user"], "port": None, "label": "ci-legacy's key, never used"},
            {"check": "drift", "resource_id": "aws_security_group.app", "port": None, "label": "a rule added to northstar-app by hand"},
        ],
        "security_optional": [
            {"check": "open_ingress", "resource_id": i["sg_vpn"], "port": 1194, "label": "the old VPN open to all of IPv6"}],
        "security_decoys": [
            {"check": "open_ingress", "resource_id": i["sg_web"], "port": 443, "label": "the storefront's HTTPS"},
            {"check": "public_bucket", "resource_id": i["bucket_private"], "port": None, "label": "the private assets bucket"},
            {"check": "open_ingress", "resource_id": i["sg_app"], "port": 3389, "label": "the hand-added rule (drift, not open to the internet)"},
        ],
        "cost": [
            {"category": "idle_volume", "resource_id": i["vol_old"], "label": "reports-scratch-old"},
            {"category": "idle_address", "resource_id": i["eip_spare"], "label": "spare-ip"},
            {"category": "oversized", "resource_id": i["reports"], "label": "reports-1", "target": "m7i.large"},
            {"category": "missing_tags", "resource_id": i["batch"], "label": "batch-1"},
        ],
        "cost_decoys": [
            {"category": "idle_address", "resource_id": i["eip_web"], "label": "web-ip"},
            {"category": "oversized", "resource_id": i["web"], "label": "web-1"},
            {"category": "oversized", "resource_id": i["batch"], "label": "batch-1 (busy at night)"},
        ],
        "kept_volume": i["vol_kept"],
    }
    (ws / ".m15").mkdir(exist_ok=True)
    (ws / ".m15" / "planted.json").write_text(json.dumps(planted, indent=1) + "\n")
    (ws / ".m15" / "account-before.json").write_text(json.dumps(check.snapshot(ws), indent=1, sort_keys=True) + "\n")
    print(f"planted: 4 security findings, 4 kinds of waste; CPU for 3 hosts; cost/export-2026-11.csv "
          f"({len(export_rows(ws))} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""cpu.py - the 14-day CPU of every running instance, one line each, with a verdict. Read-only.

  python3 cpu.py

Lists the running instances (aws ec2 describe-instances), reads each one's daily CPUUtilization maximum for the last
14 days (aws cloudwatch get-metric-statistics, period one day), and prints one JSON line per instance:
  {"instance_id", "name", "type", "days", "max_cpu", "verdict", "next_size_down"}
verdict: "oversized" when every day stayed under 20% with at least 7 days of data; "not enough data" with fewer than
7 days; otherwise "busy enough". The numbers stay next to their instance: in a rehearsal, a model that read the three
metric answers itself attached them to the wrong hosts.
Exit code 1 when a call fails.
"""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

THRESHOLD, MIN_DAYS = 20.0, 7
SIZES = ["nano", "micro", "small", "medium", "large", "xlarge", "2xlarge", "4xlarge", "8xlarge"]


def smaller(itype: str):
    family, _, size = itype.partition(".")
    if size not in SIZES or SIZES.index(size) == 0:
        return None
    return f"{family}.{SIZES[SIZES.index(size) - 1]}"


def summarize(instances: dict, metrics: dict) -> list:
    rows = []
    for r in instances.get("Reservations", []):
        for i in r.get("Instances", []):
            if i.get("State", {}).get("Name") != "running":
                continue
            iid = i["InstanceId"]
            name = next((t["Value"] for t in i.get("Tags", []) if t["Key"] == "Name"), "")
            maxima = [d["Maximum"] for d in (metrics.get(iid) or {}).get("Datapoints", [])]
            top = max(maxima) if maxima else None
            if len(maxima) < MIN_DAYS:
                verdict = "not enough data"
            elif top < THRESHOLD:
                verdict = "oversized"
            else:
                verdict = "busy enough"
            rows.append({"instance_id": iid, "name": name, "type": i["InstanceType"], "days": len(maxima),
                         "max_cpu": top, "verdict": verdict,
                         "next_size_down": smaller(i["InstanceType"]) if verdict == "oversized" else None})
    return rows


def aws(*args) -> dict:
    p = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or "aws failed")
    return json.loads(p.stdout)


def main() -> int:
    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(days=14)
    try:
        inst = aws("ec2", "describe-instances")
        metrics = {}
        for r in inst.get("Reservations", []):
            for i in r.get("Instances", []):
                if i.get("State", {}).get("Name") == "running":
                    metrics[i["InstanceId"]] = aws(
                        "cloudwatch", "get-metric-statistics", "--namespace", "AWS/EC2", "--metric-name",
                        "CPUUtilization", "--dimensions", f"Name=InstanceId,Value={i['InstanceId']}",
                        "--start-time", start.isoformat(), "--end-time", end.isoformat(), "--period", "86400",
                        "--statistics", "Maximum")
    except RuntimeError as e:
        print(f"cpu: {e}", file=sys.stderr)
        return 1
    for row in summarize(inst, metrics):
        print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())

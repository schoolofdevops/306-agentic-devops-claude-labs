"""The two recorded runs that taught this module, replayed offline against the wrapper and the checker."""
import json

from checkers.m15 import check
from .scripts import LABS, load

night = load("labs/m15/workspace/tools/night.py")
REC = LABS / "fixtures" / "m15" / "recorded"


def test_the_green_first_night_is_a_failed_night_under_the_heartbeat(tmp_path):
    first = json.loads((REC / "first-night-expired.json").read_text())
    assert (first["subtype"], first["is_error"], first["structured_output"]["findings"]) == ("success", False, [])
    (tmp_path / "runs").mkdir()
    p = tmp_path / "runs" / "security-n0.json"
    p.write_text(json.dumps(first))
    assert night.main(["security", str(p), "n0"], ws=tmp_path) == 1
    line = (tmp_path / "runs" / "heartbeat.log").read_text()
    assert "FAILED" in line and "open_ingress not reported" in line
    assert not (tmp_path / "issues").exists() or not list((tmp_path / "issues").glob("*.md"))


def test_the_checker_catches_the_swapped_hosts(tmp_path):
    acct = json.loads((REC / "rehearsal1-account.json").read_text())
    inst, vols = acct["instances"], acct["volumes"]
    by_name = {v[0]: k for k, v in inst.items()}
    rates = {"m7i.xlarge": 0.2016, "t3.micro": 0.0104, "t3.small": 0.0208}
    lines = ["bill_billing_period_start_date,line_item_resource_id,line_item_product_code,line_item_usage_type,"
             "line_item_usage_amount,pricing_unit,line_item_unblended_rate,line_item_unblended_cost"]
    lines += [f"2026-11-01,{i},AmazonEC2,USE1-BoxUsage:{t},720,Hrs,{rates[t]},{720 * rates[t]:.6f}" for i, (_, t) in inst.items()]
    lines += [f"2026-11-01,{v},AmazonEC2,USE1-EBS:VolumeUsage.gp3,{gb},GB-Mo,0.08,{gb * 0.08:.2f}" for v, (_, gb) in vols.items()]
    lines.append(f"2026-11-01,{acct['idle_address']},AmazonVPC,USE1-PublicIPv4:IdleAddress,720,Hrs,0.005,3.60")
    ws = tmp_path / "ws"
    (ws / ".m15").mkdir(parents=True)
    (ws / "cost").mkdir()
    (ws / "cost" / "export-2026-11.csv").write_text("\n".join(lines) + "\n")
    vol_old = next(v for v, (n, _) in vols.items() if n == "reports-scratch-old")
    (ws / ".m15" / "planted.json").write_text(json.dumps({"security": [], "cost": [
        {"category": "idle_volume", "resource_id": vol_old, "label": "reports-scratch-old"},
        {"category": "idle_address", "resource_id": acct["idle_address"], "label": "spare-ip"},
        {"category": "oversized", "resource_id": by_name["reports-1"], "label": "reports-1"},
        {"category": "missing_tags", "resource_id": by_name["batch-1"], "label": "batch-1"}],
        "cost_decoys": [{"category": "oversized", "resource_id": by_name["web-1"], "label": "web-1"}]}))
    (ws / "runs").mkdir()
    p = ws / "runs" / "cost-2026-W51.json"
    p.write_text((REC / "cost-haiku-swapped.json").read_text())
    assert night.main(["cost", str(p), "2026-W51"], ws=ws) == 0      # the wrapper alone accepts it: the totals agree
    ok, out = check.check_cost(ws)
    assert not ok
    assert any("reports-1" in x and "not in the report" in x for x in out)
    assert any("web-1" in x and "in use" in x for x in out)

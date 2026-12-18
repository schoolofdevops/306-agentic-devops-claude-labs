"""savings.py: the arithmetic of the weekly cost report, from the saved export and the rates file."""
import json
import subprocess
import sys

from .scripts import LABS, load

savings = load("skills/finops-audit/scripts/savings.py")
SCRIPT = LABS / "skills/finops-audit/scripts/savings.py"

EXPORT = """bill_billing_period_start_date,line_item_resource_id,line_item_product_code,line_item_usage_type,line_item_usage_amount,pricing_unit,line_item_unblended_rate,line_item_unblended_cost
2026-11-01,vol-idle,AmazonEC2,USE1-EBS:VolumeUsage.gp3,200,GB-Mo,0.08,16.00
2026-11-01,eipalloc-spare,AmazonVPC,USE1-PublicIPv4:IdleAddress,720,Hrs,0.005,3.60
2026-11-01,i-big,AmazonEC2,USE1-BoxUsage:m7i.xlarge,720,Hrs,0.2016,145.152
2026-11-01,i-batch,AmazonEC2,USE1-BoxUsage:t3.small,720,Hrs,0.0208,14.976
2026-11-01,vol-root,AmazonEC2,USE1-EBS:VolumeUsage.gp2,8,GB-Mo,0.10,0.80
"""


def write(tmp_path):
    p = tmp_path / "export.csv"
    p.write_text(EXPORT)
    return p


def test_idle_volume_saves_its_whole_monthly_cost(tmp_path):
    r = savings.compute(write(tmp_path), idle_volumes=["vol-idle"])
    assert r["items"][0]["saving"] == "16.00"
    assert r["total_saving"] == "16.00"


def test_rightsizing_uses_the_hours_in_the_export_and_the_target_rate(tmp_path):
    r = savings.compute(write(tmp_path), rightsize={"i-big": "m7i.large"})
    item = r["items"][0]
    assert (item["now"], item["after"], item["saving"]) == ("145.15", "72.58", "72.58")
    assert "720 h x 0.1008" in item["arithmetic"]


def test_total_is_the_sum_of_the_rounded_lines(tmp_path):
    r = savings.compute(write(tmp_path), idle_volumes=["vol-idle"], idle_addresses=["eipalloc-spare"],
                        rightsize={"i-big": "m7i.large"})
    assert r["total_saving"] == "92.18"


def test_untagged_spend_is_listed_but_not_counted_as_saving(tmp_path):
    r = savings.compute(write(tmp_path), untagged=["i-batch"])
    assert r["total_saving"] == "0.00"
    assert r["untagged"][0] == {"resource_id": "i-batch", "monthly": "14.98"}


def test_a_resource_missing_from_the_export_is_an_error(tmp_path):
    try:
        savings.compute(write(tmp_path), idle_volumes=["vol-nope"])
    except savings.SavingsError as e:
        assert "vol-nope" in str(e)
    else:
        raise AssertionError("expected an error")


def test_unknown_target_type_is_an_error(tmp_path):
    try:
        savings.compute(write(tmp_path), rightsize={"i-big": "x9.huge"})
    except savings.SavingsError as e:
        assert "x9.huge" in str(e)
    else:
        raise AssertionError("expected an error")


def test_command_line_prints_a_table_and_the_total(tmp_path):
    out = subprocess.run([sys.executable, str(SCRIPT), "--export", str(write(tmp_path)), "--idle-volume", "vol-idle",
                          "--rightsize", "i-big=m7i.large"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "| vol-idle |" in out.stdout
    assert "Total saving: 88.58 USD a month" in out.stdout


def test_json_output(tmp_path):
    out = subprocess.run([sys.executable, str(SCRIPT), "--export", str(write(tmp_path)), "--idle-address",
                          "eipalloc-spare", "--json"], capture_output=True, text=True)
    assert json.loads(out.stdout)["total_saving"] == "3.60"

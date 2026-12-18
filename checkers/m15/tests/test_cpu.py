"""cpu.py: one line per running instance with its own 14-day CPU, so no number is matched to a host by hand."""
from .scripts import load

cpu = load("skills/finops-audit/scripts/cpu.py")

INSTANCES = {"Reservations": [{"Instances": [
    {"InstanceId": "i-big", "InstanceType": "m7i.xlarge", "State": {"Name": "running"}, "Tags": [{"Key": "Name", "Value": "reports-1"}]},
    {"InstanceId": "i-web", "InstanceType": "t3.micro", "State": {"Name": "running"}, "Tags": [{"Key": "Name", "Value": "web-1"}]},
    {"InstanceId": "i-new", "InstanceType": "t3.small", "State": {"Name": "running"}},
    {"InstanceId": "i-off", "InstanceType": "t3.small", "State": {"Name": "stopped"}},
]}]}


def days(*maxima):
    return {"Datapoints": [{"Timestamp": f"2026-12-{4 + i:02d}T00:00:00+00:00", "Maximum": m} for i, m in enumerate(maxima)]}


def test_each_running_instance_gets_its_own_numbers():
    rows = cpu.summarize(INSTANCES, {"i-big": days(*[6.4] * 14), "i-web": days(*[51.9] * 14), "i-new": days(3, 4)})
    by = {r["instance_id"]: r for r in rows}
    assert set(by) == {"i-big", "i-web", "i-new"}
    assert by["i-big"]["name"] == "reports-1" and by["i-big"]["max_cpu"] == 6.4 and by["i-big"]["verdict"] == "oversized"
    assert by["i-web"]["verdict"] == "busy enough"
    assert by["i-new"]["verdict"] == "not enough data" and by["i-new"]["days"] == 2


def test_one_busy_day_is_enough_to_keep_the_size():
    rows = cpu.summarize(INSTANCES, {"i-big": days(*([5] * 13 + [35])), "i-web": days(), "i-new": days()})
    assert {r["instance_id"]: r["verdict"] for r in rows}["i-big"] == "busy enough"


def test_next_size_down_in_the_same_family():
    assert cpu.smaller("m7i.xlarge") == "m7i.large"
    assert cpu.smaller("t3.small") == "t3.micro"
    assert cpu.smaller("t3.nano") is None

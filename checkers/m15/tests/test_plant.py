"""plant.py's precheck: refuse to plant into a Floci that already holds other resources (Module 7's, a half plant)."""
from .scripts import load

plant = load("labs/m15/plant.py")

FRESH = {"vpcs": [{"VpcId": "vpc-a", "IsDefault": True}], "instances": [], "buckets": []}


def test_a_fresh_floci_is_fine():
    assert plant.foreign(**FRESH) == []


def test_other_vpcs_instances_or_buckets_are_named():
    found = plant.foreign(vpcs=FRESH["vpcs"] + [{"VpcId": "vpc-m7", "IsDefault": False}],
                          instances=["i-1", "i-2"], buckets=["northstar-assets-m7"])
    assert any("1 VPC" in x for x in found) and any("2 instances" in x for x in found)
    assert any("northstar-assets-m7" in x for x in found)


def test_keep_until_is_44_days_after_the_plant():
    assert plant.keep_until("2026-12-18") == "2027-01-31"

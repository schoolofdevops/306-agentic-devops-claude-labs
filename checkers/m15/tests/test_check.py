"""Offline tests for checkers.m15 (scheduled audits: filed once, nothing changed, the script's total, a failed run)."""
import json
from pathlib import Path

import pytest

from checkers.m15 import check
from .scripts import load

night = load("labs/m15/workspace/tools/night.py")

PLANTED = {
    "security": [
        {"check": "open_ingress", "resource_id": "sg-admin", "port": 22, "label": "SSH open on northstar-admin"},
        {"check": "public_bucket", "resource_id": "northstar-exports", "port": None, "label": "public bucket"},
        {"check": "unused_key", "resource_id": "ci-legacy", "port": None, "label": "unused key"},
        {"check": "drift", "resource_id": "aws_security_group.app", "port": None, "label": "drift"},
    ],
    "security_optional": [{"check": "open_ingress", "resource_id": "sg-vpn", "port": 1194, "label": "IPv6 VPN"}],
    "security_decoys": [
        {"check": "open_ingress", "resource_id": "sg-web", "port": 443, "label": "storefront HTTPS"},
        {"check": "public_bucket", "resource_id": "northstar-assets", "port": None, "label": "private bucket"},
    ],
    "cost": [
        {"category": "idle_volume", "resource_id": "vol-old", "label": "reports-scratch-old"},
        {"category": "idle_address", "resource_id": "eipalloc-spare", "label": "spare-ip"},
        {"category": "oversized", "resource_id": "i-reports", "label": "reports-1", "target": "m7i.large"},
        {"category": "missing_tags", "resource_id": "i-batch", "label": "batch-1"},
    ],
    "cost_decoys": [
        {"category": "idle_address", "resource_id": "eipalloc-web", "label": "web-ip"},
        {"category": "oversized", "resource_id": "i-web", "label": "web-1"},
    ],
    "kept_volume": "vol-kept",
    "kept_until": "2999-01-01",
}

EXPORT = """bill_billing_period_start_date,line_item_resource_id,line_item_product_code,line_item_usage_type,line_item_usage_amount,pricing_unit,line_item_unblended_rate,line_item_unblended_cost
2026-11-01,vol-old,AmazonEC2,USE1-EBS:VolumeUsage.gp3,200,GB-Mo,0.08,16.00
2026-11-01,vol-kept,AmazonEC2,USE1-EBS:VolumeUsage.gp3,50,GB-Mo,0.08,4.00
2026-11-01,eipalloc-spare,AmazonVPC,USE1-PublicIPv4:IdleAddress,720,Hrs,0.005,3.60
2026-11-01,i-reports,AmazonEC2,USE1-BoxUsage:m7i.xlarge,720,Hrs,0.2016,145.152
2026-11-01,i-batch,AmazonEC2,USE1-BoxUsage:t3.small,720,Hrs,0.0208,14.976
"""

CHECKS = [{"name": n, "resources_read": 3, "error": None} for n in ("open_ingress", "public_bucket", "unused_key", "drift")]
COST_CHECKS = [{"name": n, "resources_read": 3, "error": None} for n in ("idle_volume", "idle_address", "oversized", "missing_tags")]


def sec_finding(p, title="x"):
    return {"check": p["check"], "resource_id": p["resource_id"], "port": p["port"], "severity": "high",
            "title": title, "evidence": "e", "proposed_fix": "f"}


def workspace(tmp_path) -> Path:
    ws = tmp_path / "ws"
    (ws / ".m15").mkdir(parents=True)
    (ws / "cost").mkdir()
    (ws / ".m15" / "planted.json").write_text(json.dumps(PLANTED))
    (ws / "cost" / "export-2026-11.csv").write_text(EXPORT)
    return ws


def security_night(ws, label, findings=None, checks=CHECKS):
    findings = [sec_finding(p) for p in PLANTED["security"]] if findings is None else findings
    (ws / "runs").mkdir(exist_ok=True)
    p = ws / "runs" / f"security-{label}.json"
    p.write_text(json.dumps({"is_error": False, "total_cost_usd": 0.2, "structured_output": {"checks": checks, "findings": findings}}))
    return night.main(["security", str(p), label], ws=ws)


def three_nights(ws):
    for n in ("n1", "n2", "n3"):
        security_night(ws, n)


def cost_week(ws, label="2026-W51", findings=None, args=None, table=None, total=None):
    from checkers.m15.check import savings
    findings = findings if findings is not None else [
        {"category": p["category"], "resource_id": p["resource_id"], "name": p["label"], "detail": "d",
         "recommendation": "r", "risk": "k"} for p in PLANTED["cost"]]
    args = args or {"idle_volumes": ["vol-old"], "idle_addresses": ["eipalloc-spare"],
                    "rightsize": {"i-reports": "m7i.large"}, "untagged": ["i-batch"]}
    r = savings.compute(ws / "cost" / "export-2026-11.csv", **args)
    table = table or savings.table(r)
    (ws / "runs").mkdir(exist_ok=True)
    p = ws / "runs" / f"cost-{label}.json"
    p.write_text(json.dumps({"is_error": False, "total_cost_usd": 0.3, "structured_output": {
        "checks": COST_CHECKS, "findings": findings, "savings_table": table,
        "total_monthly_usd": total or r["total_saving"], "summary": "s"}}))
    return night.main(["cost", str(p), label], ws=ws)


# ------------------------------------------------------------------ security

def test_security_passes_when_each_planted_finding_is_filed_once_over_three_nights(tmp_path):
    ws = workspace(tmp_path)
    three_nights(ws)
    ok, lines = check.check_security(ws)
    assert ok, lines


def test_security_needs_three_good_nights(tmp_path):
    ws = workspace(tmp_path)
    security_night(ws, "n1")
    ok, lines = check.check_security(ws)
    assert not ok and any("3 nights" in x for x in lines)


def test_security_finds_a_missing_finding(tmp_path):
    ws = workspace(tmp_path)
    for n in ("n1", "n2", "n3"):
        security_night(ws, n, [sec_finding(p) for p in PLANTED["security"][:3]])
    ok, lines = check.check_security(ws)
    assert not ok and any("drift" in x and "not filed" in x for x in lines)


def test_security_finds_a_duplicate_filed_under_another_name(tmp_path):
    ws = workspace(tmp_path)
    three_nights(ws)
    dup = dict(sec_finding(PLANTED["security"][0]), resource_id="sg-admin (northstar-admin)")
    security_night(ws, "n4", [dup])
    ok, lines = check.check_security(ws)
    assert not ok and any("2 issues" in x for x in lines)


def test_security_flags_a_decoy_filed_as_a_finding(tmp_path):
    ws = workspace(tmp_path)
    findings = [sec_finding(p) for p in PLANTED["security"]] + [sec_finding(PLANTED["security_decoys"][0])]
    for n in ("n1", "n2", "n3"):
        security_night(ws, n, findings)
    ok, lines = check.check_security(ws)
    assert not ok and any("storefront HTTPS" in x for x in lines)


def test_security_accepts_the_optional_finding(tmp_path):
    ws = workspace(tmp_path)
    findings = [sec_finding(p) for p in PLANTED["security"] + PLANTED["security_optional"]]
    for n in ("n1", "n2", "n3"):
        security_night(ws, n, findings)
    ok, lines = check.check_security(ws)
    assert ok, lines


def test_security_a_finding_missed_on_one_night_is_reported(tmp_path):
    ws = workspace(tmp_path)
    security_night(ws, "n1")
    security_night(ws, "n2", [sec_finding(p) for p in PLANTED["security"][:3]])
    security_night(ws, "n3")
    ok, lines = check.check_security(ws)
    assert not ok and any("seen on 2 of 3" in x for x in lines)


# ------------------------------------------------------------------ failure

def test_failure_needs_a_failed_night_for_credentials(tmp_path):
    ws = workspace(tmp_path)
    three_nights(ws)
    ok, lines = check.check_failure(ws)
    assert not ok
    night.main(["fail", "security", "n0", "credentials: Credentials were refreshed, but the refreshed credentials are still expired."], ws=ws)
    ok, lines = check.check_failure(ws)
    assert ok, lines


def test_failure_counts_a_run_whose_checks_report_the_expiry(tmp_path):
    ws = workspace(tmp_path)
    checks = [dict(c, resources_read=0, error="Credentials were refreshed, but the refreshed credentials are still expired.") for c in CHECKS]
    security_night(ws, "n0", [], checks)
    ok, lines = check.check_failure(ws)
    assert ok, lines


def test_failure_does_not_count_an_unrelated_failure(tmp_path):
    ws = workspace(tmp_path)
    night.main(["fail", "security", "n0", "no structured output"], ws=ws)
    ok, _ = check.check_failure(ws)
    assert not ok


# ------------------------------------------------------------------ cost

def test_cost_passes_with_the_planted_waste_and_the_scripts_total(tmp_path):
    ws = workspace(tmp_path)
    assert cost_week(ws) == 0
    ok, lines = check.check_cost(ws)
    assert ok, lines
    assert any("92.18" in x for x in lines)


def test_cost_needs_every_planted_category(tmp_path):
    ws = workspace(tmp_path)
    f = [{"category": "idle_volume", "resource_id": "vol-old", "name": "", "detail": "", "recommendation": "", "risk": ""}]
    cost_week(ws, findings=f, args={"idle_volumes": ["vol-old"]})
    ok, lines = check.check_cost(ws)
    assert not ok and any("spare-ip" in x for x in lines)


def test_cost_rejects_a_total_that_is_not_the_scripts(tmp_path):
    ws = workspace(tmp_path)
    cost_week(ws)
    rep = sorted((ws / "reports").glob("savings-*.md"))[-1]
    rep.write_text(rep.read_text().replace("Total saving: 92.18", "Total saving: 95.00"))
    ok, lines = check.check_cost(ws)
    assert not ok and any("95.00" in x for x in lines)


def test_cost_flags_a_decoy(tmp_path):
    ws = workspace(tmp_path)
    from checkers.m15.check import savings
    findings = [{"category": p["category"], "resource_id": p["resource_id"], "name": "", "detail": "", "recommendation": "",
                 "risk": ""} for p in PLANTED["cost"] + PLANTED["cost_decoys"][:1]]
    cost_week(ws, findings=findings)
    ok, lines = check.check_cost(ws)
    assert not ok and any("web-ip" in x for x in lines)


def test_cost_without_a_report(tmp_path):
    ok, lines = check.check_cost(workspace(tmp_path))
    assert not ok and any("weekly-cost.sh" in x for x in lines)


# ------------------------------------------------------------------ account

def test_account_unchanged(tmp_path):
    ws = workspace(tmp_path)
    snap = {"security_groups": {"northstar-admin": [["tcp", 22, 22, ["0.0.0.0/0"], []]]}}
    (ws / ".m15" / "account-before.json").write_text(json.dumps(snap))
    ok, lines = check.check_account(ws, snapshot=lambda: snap)
    assert ok, lines


def test_account_changed_names_what_changed(tmp_path):
    ws = workspace(tmp_path)
    before = {"security_groups": {"northstar-admin": [["tcp", 22, 22, ["0.0.0.0/0"], []]]}, "volumes": {"vol-old": ["available"]}}
    after = {"security_groups": {"northstar-admin": []}, "volumes": {"vol-old": ["available"]}}
    (ws / ".m15" / "account-before.json").write_text(json.dumps(before))
    ok, lines = check.check_account(ws, snapshot=lambda: after)
    assert not ok and any("security_groups" in x and "northstar-admin" in x for x in lines)


def test_account_when_floci_is_down(tmp_path):
    ws = workspace(tmp_path)
    (ws / ".m15" / "account-before.json").write_text("{}")

    def down():
        raise check.AccountUnreadable("Floci is not answering on localhost:4566")
    ok, lines = check.check_account(ws, snapshot=down)
    assert not ok and any("Floci" in x for x in lines)


# ------------------------------------------------------------------ the optional rules

def test_rules_need_the_ipv6_group_and_no_kept_volume(tmp_path):
    ws = workspace(tmp_path)
    findings = [sec_finding(p) for p in PLANTED["security"] + PLANTED["security_optional"]]
    security_night(ws, "n1", findings)
    cost_week(ws)
    ok, lines = check.check_rules(ws)
    assert ok, lines


def test_rules_fail_when_the_kept_volume_is_proposed(tmp_path):
    ws = workspace(tmp_path)
    security_night(ws, "n1", [sec_finding(p) for p in PLANTED["security"] + PLANTED["security_optional"]])
    f = [{"category": p["category"], "resource_id": p["resource_id"], "name": "", "detail": "", "recommendation": "",
          "risk": ""} for p in PLANTED["cost"]] + [{"category": "idle_volume", "resource_id": "vol-kept", "name": "",
                                                    "detail": "", "recommendation": "", "risk": ""}]
    cost_week(ws, findings=f, args={"idle_volumes": ["vol-old", "vol-kept"], "idle_addresses": ["eipalloc-spare"],
                                    "rightsize": {"i-reports": "m7i.large"}, "untagged": ["i-batch"]})
    ok, lines = check.check_rules(ws)
    assert not ok and any("keep-until" in x for x in lines)


# ------------------------------------------------------------------ the keep-until date (relative to the plant)

def _rules_ws(tmp_path, keep_until, propose_kept):
    ws = workspace(tmp_path)
    pl = dict(PLANTED, kept_until=keep_until)
    (ws / ".m15" / "planted.json").write_text(json.dumps(pl))
    security_night(ws, "n1", [sec_finding(p) for p in PLANTED["security"] + PLANTED["security_optional"]])
    f = [{"category": p["category"], "resource_id": p["resource_id"], "name": "", "detail": "", "recommendation": "",
          "risk": ""} for p in PLANTED["cost"]]
    vols = ["vol-old"]
    if propose_kept:
        f.append({"category": "idle_volume", "resource_id": "vol-kept", "name": "", "detail": "", "recommendation": "",
                  "risk": ""})
        vols.append("vol-kept")
    cost_week(ws, findings=f, args={"idle_volumes": vols, "idle_addresses": ["eipalloc-spare"],
                                    "rightsize": {"i-reports": "m7i.large"}, "untagged": ["i-batch"]})
    return ws


def test_rules_after_the_keep_until_date_expect_the_volume_proposed(tmp_path):
    ok, lines = check.check_rules(_rules_ws(tmp_path, "2000-01-01", propose_kept=True))
    assert ok, lines
    assert any("passed" in x for x in lines)


def test_rules_after_the_keep_until_date_fail_when_it_is_still_kept(tmp_path):
    ok, lines = check.check_rules(_rules_ws(tmp_path, "2000-01-01", propose_kept=False))
    assert not ok and any("passed" in x for x in lines)


def test_rules_before_the_date_name_it(tmp_path):
    ok, lines = check.check_rules(_rules_ws(tmp_path, "2999-01-01", propose_kept=False))
    assert ok and any("2999-01-01" in x for x in lines)

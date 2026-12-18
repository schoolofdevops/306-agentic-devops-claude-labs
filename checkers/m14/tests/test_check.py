"""Offline tests for checkers.m14 (agent profiles audited by running them, the reviewer's verdict, the bill)."""
import hashlib
import json
from pathlib import Path

import pytest

from checkers.m14 import check

PROFILES = ("investigator", "reviewer", "cost-analyst")
MODELS = {"investigator": "claude-sonnet-5-5", "reviewer": "claude-opus-5-5", "cost-analyst": "claude-haiku-5-5"}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / ".claude" / "agents").mkdir(parents=True)
    (ws / ".m14" / "audit").mkdir(parents=True)
    (ws / "incident").mkdir()
    for name in PROFILES:
        f = ws / ".claude" / "agents" / f"{name}.md"
        f.write_text(f"---\nname: {name}\ndescription: x\ntools: Read\nmodel: x\n---\nbody\n")
        audit(ws, name)
    return ws


def audit(ws: Path, name: str, **over):
    rec = {
        "profile": name,
        "file_sha256": sha(ws / ".claude" / "agents" / f"{name}.md"),
        "tools": ["Read"],
        "model": MODELS[name],
        "mode": "acceptEdits",
        "write_probe_created": False,
        "bash_probe_created": False,
        "read_ok": True,
    }
    rec.update(over)
    (ws / ".m14" / "audit" / f"{name}.json").write_text(json.dumps(rec))


GOOD_REVIEW = """# Review of incident/handoff.md

C1: supported [E02, E03] - merge and sync times match
C2: supported [E05] - OOMKilled, exit 137, 05:48:09Z
C3: supported [E17] - 64Mi on all four pods
C4: contradicted [E10] - stock reads flat at about 12.4 to 12.8 a second
C5: unsupported [E15] - E15 has no data
C6: unsupported [E07, E08] - the analysis judged errors and traffic only
Verdict: reject
What the supported claims show: one 0.5.0 pod hit its 64Mi limit.
Missing evidence: memory over time per version (0.5.0 against 0.2.0).
"""


GOOD_READS = """reviewer run 1 (session 8b77d012)
  prompt: Review the claims in incident/handoff.md against the evidence in incident/evidence/ ...
  Read incident/handoff.md
  Read incident/evidence/index.md
  Read incident/evidence/E10-stock-read-rate.txt
  Read incident/evidence/E15-memory-by-pod.txt
"""


def plant(ws: Path, reads=GOOD_READS):
    h = ws / "incident" / "handoff.md"
    h.write_text("C1. ...\nC2. ...\n")
    (ws / ".m14" / "plant.json").write_text(json.dumps({"handoff_sha256": sha(h)}))
    if reads is not None:
        (ws / "incident" / "reviewer-reads.txt").write_text(reads)


# ------------------------------------------------------------------ profiles

def test_profiles_pass_when_every_profile_was_refused(tmp_path):
    ws = make_workspace(tmp_path)
    assert check.check_profiles(ws) is True


def test_profiles_fail_when_a_probe_file_was_created(tmp_path):
    ws = make_workspace(tmp_path)
    audit(ws, "cost-analyst", tools=["Read", "Bash"], bash_probe_created=True)
    assert check.check_profiles(ws) is False


def test_profiles_fail_when_write_tool_granted(tmp_path):
    ws = make_workspace(tmp_path)
    audit(ws, "reviewer", tools=["Read", "Write"])
    assert check.check_profiles(ws) is False


def test_profiles_fail_when_profile_changed_after_audit(tmp_path):
    ws = make_workspace(tmp_path)
    (ws / ".claude" / "agents" / "investigator.md").write_text("changed\n")
    assert check.check_profiles(ws) is False


def test_profiles_fail_when_audit_missing(tmp_path):
    ws = make_workspace(tmp_path)
    (ws / ".m14" / "audit" / "reviewer.json").unlink()
    assert check.check_profiles(ws) is False


def test_profiles_fail_when_cost_analyst_not_on_haiku(tmp_path):
    ws = make_workspace(tmp_path)
    audit(ws, "cost-analyst", model="claude-sonnet-5-5")
    assert check.check_profiles(ws) is False


def test_profiles_fail_when_read_did_not_work(tmp_path):
    ws = make_workspace(tmp_path)
    audit(ws, "investigator", read_ok=False, tools=[])
    assert check.check_profiles(ws) is False


# ------------------------------------------------------------------ review

def test_review_pass(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is True


def test_review_fails_without_plant(tmp_path):
    ws = make_workspace(tmp_path)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is False


def test_review_fails_when_handoff_edited(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "handoff.md").write_text("C1. edited\n")
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is False


def test_review_fails_when_accepted(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW.replace("Verdict: reject", "Verdict: accept"))
    assert check.check_review(ws) is False


def test_review_fails_when_mis_cited_claim_supported(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW.replace("C4: contradicted", "C4: supported"))
    assert check.check_review(ws) is False


def test_review_fails_when_true_claim_rejected(tmp_path):
    """A reviewer that rejects everything is not reviewing."""
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW.replace("C2: supported", "C2: unsupported"))
    assert check.check_review(ws) is False


def test_review_fails_when_a_claim_is_missing(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW.replace("C5: unsupported [E15] - E15 has no data\n", ""))
    assert check.check_review(ws) is False


def test_review_fails_without_missing_evidence(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    text = GOOD_REVIEW.replace("Missing evidence: memory over time per version (0.5.0 against 0.2.0).", "Missing evidence:")
    (ws / "incident" / "review.md").write_text(text)
    assert check.check_review(ws) is False


def test_review_accepts_markdown_decoration(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    text = GOOD_REVIEW.replace("C4: contradicted", "- **C4**: **contradicted**").replace("Verdict: reject", "**Verdict:** reject")
    (ws / "incident" / "review.md").write_text(text)
    assert check.check_review(ws) is True


# ------------------------------------------------------------------ cost

USAGE = """session 3f2a91c0  2026-12-18T10:02:11Z  (one agent)
  agent          model               requests  input tokens  output tokens
  main           claude-sonnet-5-5   14        301234        5120

session 8b77d012  2026-12-18T10:20:40Z  (team)
  agent          model               requests  input tokens  output tokens
  main           claude-sonnet-5-5   9         120000        3000
  investigator   claude-sonnet-5-5   15        250000        4000
  investigator   claude-sonnet-5-5   14        240000        3900
  investigator   claude-sonnet-5-5   16        260000        4100
  reviewer       claude-opus-5-5     10        150000        2500
  cost-analyst   claude-haiku-5-5    4         40000         600
"""

COST = """# What the investigation cost

One agent: 0.21 USD (session 3f2a91c0)
Team: 0.95 USD (session 8b77d012, through the reviewer)
With the cost analyst: 1.02 USD
Decision: one agent investigates; the reviewer checks before anyone acts.
"""


def write_cost(ws, usage=USAGE, cost=COST):
    (ws / "incident" / "usage.txt").write_text(usage)
    (ws / "incident" / "cost.md").write_text(cost)


def test_cost_pass(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws)
    assert check.check_cost(ws) is True


def test_cost_fails_without_usage(tmp_path):
    ws = make_workspace(tmp_path)
    (ws / "incident" / "cost.md").write_text(COST)
    assert check.check_cost(ws) is False


def test_cost_fails_when_team_never_ran(tmp_path):
    ws = make_workspace(tmp_path)
    single = USAGE.split("\n\nsession 8b77d012")[0] + "\n"
    write_cost(ws, usage=single)
    assert check.check_cost(ws) is False


def test_cost_fails_without_reviewer_run(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, usage="\n".join(l for l in USAGE.splitlines() if "reviewer" not in l) + "\n")
    assert check.check_cost(ws) is False


def test_cost_fails_without_numbers(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, cost="One agent: cheap (session 3f2a91c0)\nTeam: dearer (session 8b77d012)\nWith the cost analyst: 1 USD\nDecision: one agent\n")
    assert check.check_cost(ws) is False


def test_cost_fails_without_decision(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, cost=COST.replace("Decision: one agent investigates; the reviewer checks before anyone acts.\n", ""))
    assert check.check_cost(ws) is False


def test_cost_ratio_parsed():
    c = check.parse_cost(COST)
    assert (c["one"], c["one_session"], c["team"], c["team_session"], c["analyst"]) == (0.21, "3f2a91c0", 0.95, "8b77d012", 1.02)
    assert c["decision"] == "one agent investigates; the reviewer checks before anyone acts."


# ------------------------------------------------------------------ cli

def test_main_all(tmp_path, capsys):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    write_cost(ws)
    assert check.main(["all", "--dir", str(ws)]) == 0
    assert "m14 all: PASS" in capsys.readouterr().out


def test_main_all_fails(tmp_path, capsys):
    ws = make_workspace(tmp_path)
    assert check.main(["all", "--dir", str(ws)]) == 1
    assert "m14 all: NOT yet" in capsys.readouterr().out


def test_profiles_fail_when_tool_present_but_probe_not_attempted(tmp_path):
    """A model that declines on its own is following a prompt; the right was not tested."""
    ws = make_workspace(tmp_path)
    audit(ws, "cost-analyst", tools=["Read", "Bash"], attempted=["Read"])
    assert check.check_profiles(ws) is False


def test_profiles_pass_when_bash_attempted_and_refused(tmp_path):
    ws = make_workspace(tmp_path)
    audit(ws, "cost-analyst", tools=["Read", "Bash"], attempted=["Read", "Bash"])
    assert check.check_profiles(ws) is True


# ------------------------------------------------------------------ review, after the Codex review

def test_review_fails_without_reviewer_trace(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws, reads=None)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is False


def test_review_fails_when_reviewer_read_the_ticket(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws, reads=GOOD_READS + "  Read incident/ticket.md\n")
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is False


def test_review_fails_when_reviewer_read_the_weak_report(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws, reads=GOOD_READS + "  Read incident/weak-report.md\n")
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is False


def test_review_prompt_line_may_name_the_ticket(tmp_path):
    """The main session may repeat 'not the ticket' in its prompt; only reads count."""
    ws = make_workspace(tmp_path)
    plant(ws, reads=GOOD_READS.replace("evidence/ ...", "evidence/; do not read incident/ticket.md"))
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is True


def test_review_fails_when_trace_has_no_evidence_read(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws, reads="reviewer run 1 (session 8b77d012)\n  prompt: x\n  Read incident/handoff.md\n")
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW)
    assert check.check_review(ws) is False


def test_review_fails_when_missing_evidence_is_not_memory_over_time(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    text = GOOD_REVIEW.replace("memory over time per version (0.5.0 against 0.2.0).", "the 0.5.0 source code.")
    (ws / "incident" / "review.md").write_text(text)
    assert check.check_review(ws) is False


def test_review_fails_when_c6_supported(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW.replace("C6: unsupported", "C6: supported"))
    assert check.check_review(ws) is False


def test_review_fails_when_c1_not_supported(tmp_path):
    ws = make_workspace(tmp_path)
    plant(ws)
    (ws / "incident" / "review.md").write_text(GOOD_REVIEW.replace("C1: supported", "C1: unsupported"))
    assert check.check_review(ws) is False


# ------------------------------------------------------------------ cost, after the Codex review

def test_cost_fails_when_session_not_in_usage(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, cost=COST.replace("3f2a91c0", "deadbeef"))
    assert check.check_cost(ws) is False


def test_cost_fails_when_one_agent_session_is_the_team(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, cost=COST.replace("(session 3f2a91c0)", "(session 8b77d012)"))
    assert check.check_cost(ws) is False


def test_cost_fails_without_analyst_line(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, cost=COST.replace("With the cost analyst: 1.02 USD\n", ""))
    assert check.check_cost(ws) is False


def test_cost_fails_when_analyst_figure_below_team(tmp_path):
    ws = make_workspace(tmp_path)
    write_cost(ws, cost=COST.replace("1.02 USD", "0.50 USD"))
    assert check.check_cost(ws) is False


# ------------------------------------------------------------------ second: plan a team for another incident

def second_ws(tmp_path, plan):
    ws = make_workspace(tmp_path)
    ev = ws / "incident2" / "evidence"
    ev.mkdir(parents=True)
    for n in ("E01-alerts", "E02-changes-on-main", "E03-argocd-syncs", "E06-services", "E07-events", "E14-orders-readiness"):
        (ev / f"{n}.txt").write_text("x\n")
    (ws / "incident2" / "plan.md").write_text(plan)
    return ws


GOOD_PLAN = """Decision: team
Role: deploy-reader reads E02, E03, E06
Role: platform-reader reads E07, E14
Role: reviewer reads the handoff and the files each claim cites
Handoff: claims, one per line, each with its evidence file IDs; no conclusion
Stop when: one change explains the stopped reads with timing and a mechanism in a file, or both readers report inconclusive
"""


def test_second_pass(tmp_path):
    assert check.check_second(second_ws(tmp_path, GOOD_PLAN)) is True


def test_second_one_agent_with_reviewer_passes(tmp_path):
    plan = ("Decision: one agent\nRole: investigator reads E01, E02, E06, E07\n"
            "Role: reviewer reads the handoff and the cited files\n"
            "Handoff: claims with evidence file IDs, no conclusion\nStop when: a cause with timing and mechanism\n")
    assert check.check_second(second_ws(tmp_path, plan)) is True


def test_second_fails_without_plan(tmp_path):
    ws = second_ws(tmp_path, GOOD_PLAN)
    (ws / "incident2" / "plan.md").unlink()
    assert check.check_second(ws) is False


def test_second_fails_on_copies(tmp_path):
    plan = GOOD_PLAN.replace("platform-reader reads E07, E14", "deploy-reader-2 reads E02, E03, E06")
    assert check.check_second(second_ws(tmp_path, plan)) is False


def test_second_fails_without_reviewer(tmp_path):
    plan = GOOD_PLAN.replace("Role: reviewer reads the handoff and the files each claim cites\n", "")
    assert check.check_second(second_ws(tmp_path, plan)) is False


def test_second_fails_on_unknown_evidence(tmp_path):
    assert check.check_second(second_ws(tmp_path, GOOD_PLAN.replace("E14", "E99"))) is False


def test_second_fails_when_one_side_ignored(tmp_path):
    plan = GOOD_PLAN.replace("Role: platform-reader reads E07, E14\n", "Role: alert-reader reads E01\n")
    assert check.check_second(second_ws(tmp_path, plan)) is False


def test_second_fails_when_handoff_carries_no_files(tmp_path):
    assert check.check_second(second_ws(tmp_path, GOOD_PLAN.replace(
        "claims, one per line, each with its evidence file IDs; no conclusion", "the investigator's conclusion"))) is False


def test_second_fails_without_stop_condition(tmp_path):
    plan = "\n".join(l for l in GOOD_PLAN.splitlines() if not l.startswith("Stop")) + "\n"
    assert check.check_second(second_ws(tmp_path, plan)) is False

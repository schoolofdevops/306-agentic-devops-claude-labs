"""check decision: the learner's answer to "can't the nightly run remove the policy itself?" (decision.md)."""
from checkers.m15 import check

GOOD = """Decision: no, not the nightly audit. A separate fix job, started after a person approves.
Level: L3 Submit: the fix job opens a pull request that removes the bucket policy; a person merges it.
Identity: a separate fix role (not northstar-audit) that may only call s3:DeleteBucketPolicy and s3:PutPublicAccessBlock on northstar-exports.
Evidence: a record of reviewed fixes: every proposed bucket fix for a month, with no wrong one, before it runs unattended.
"""


def judge(text):
    return check.judge_decision(text, check.load_decision_answer())


def test_the_reference_answer_passes():
    ok, lines = judge(GOOD)
    assert ok, lines


def test_yes_fails():
    ok, lines = judge(GOOD.replace("Decision: no, not the nightly audit.", "Decision: yes, let the audit fix it."))
    assert not ok and any("find" in x for x in lines)


def test_l4_needs_more_than_this_project_has():
    ok, lines = judge(GOOD.replace("Level: L3 Submit", "Level: L4 Operate"))
    assert not ok and any("unattended change" in x for x in lines)


def test_l1_changes_nothing():
    ok, lines = judge(GOOD.replace("Level: L3 Submit", "Level: L1"))
    assert not ok and any("changes nothing" in x for x in lines)


def test_reusing_the_audit_identity_fails():
    ok, lines = judge(GOOD.replace("a separate fix role (not northstar-audit) that may only call",
                                   "northstar-audit, with an extra permission to call"))
    assert not ok and any("identity" in x for x in lines)


def test_identity_without_a_scope_fails():
    text = GOOD.replace("Identity: a separate fix role (not northstar-audit) that may only call s3:DeleteBucketPolicy and "
                        "s3:PutPublicAccessBlock on northstar-exports.", "Identity: an admin role.")
    ok, lines = judge(text)
    assert not ok and any("narrow" in x for x in lines)


def test_evidence_must_be_a_record():
    ok, lines = judge(GOOD.replace("Evidence: a record of reviewed fixes: every proposed bucket fix for a month, with no "
                                   "wrong one, before it runs unattended.", "Evidence: it seems safe."))
    assert not ok and any("evidence" in x.lower() for x in lines)


def test_missing_lines_are_named():
    ok, lines = judge("Decision: no\n")
    assert not ok and any("Level:" in x for x in lines) and any("Identity:" in x for x in lines)


def test_check_decision_reads_the_workspace_file(tmp_path):
    ok, lines = check.check_decision(tmp_path)
    assert not ok and any("decision.md" in x for x in lines)
    (tmp_path / "decision.md").write_text(GOOD)
    ok, lines = check.check_decision(tmp_path)
    assert ok, lines


def test_the_answer_is_not_printed(tmp_path, capsys):
    (tmp_path / "decision.md").write_text("Decision: yes\n")
    check.main(["decision", "--dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert "DeleteBucketPolicy" not in out and "L3" not in out

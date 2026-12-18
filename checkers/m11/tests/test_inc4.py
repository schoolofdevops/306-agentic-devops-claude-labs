"""Offline tests for the M11 checker's inc4 mode: the learner's own verdict on a fourth incident, from a bundle of
evidence files, judged against what was planted (fixtures/m11/inc4/answer.json)."""
import json
import textwrap

from checkers.m11 import check

ANSWER = {"incident": 4, "kind": "change", "merge": "e" * 40, "commit": "f" * 40,
          "change_file": "changes-on-main", "mechanism_file": "services"}


def bundle(d, names=("E01-alerts.txt", "E02-changes-on-main.txt", "E06-services.txt", "E05-pods.txt")):
    ev = d / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    for n in names:
        (ev / n).write_text(f"# {n[:3]} x\n# question: q\n# command: c\n# collected: 2026-12-18T10:00:00Z\n\nbody\n")


def verdict(d, status="root cause found", change="eeeeeee", claims=None):
    bundle(d)
    if claims is None:
        claims = ["- the merge came first [E02](evidence/E02-changes-on-main.txt)",
                  "- how it acts on the reads [E06](evidence/E06-services.txt)"]
    text = textwrap.dedent(f"""\
        # INC-4: my verdict

        Status: {status}
        Change: {change}

        """) + "\n".join(claims) + "\n"
    (d / "verdict.md").write_text(text)
    return d / "verdict.md"


def test_right_change_with_timing_and_mechanism_passes(tmp_path):
    assert check.inc4_check(verdict(tmp_path), ANSWER) == []


def test_the_commit_instead_of_the_merge_passes(tmp_path):
    assert check.inc4_check(verdict(tmp_path, change="fffffff"), ANSWER) == []


def test_inconclusive_is_not_yet_without_giving_the_answer(tmp_path):
    problems = check.inc4_check(verdict(tmp_path, status="inconclusive", change="none"), ANSWER)
    assert problems and "inconclusive" in problems[0]
    assert "eeeeeee" not in " ".join(problems) and "services" not in " ".join(problems)


def test_another_change_is_not_yet(tmp_path):
    problems = check.inc4_check(verdict(tmp_path, change="1234567"), ANSWER)
    assert any("1234567" in p for p in problems)
    assert "eeeeeee" not in " ".join(problems)


def test_no_link_to_the_mechanism_is_not_yet(tmp_path):
    p = verdict(tmp_path, claims=["- the merge came first [E02](evidence/E02-changes-on-main.txt)",
                                  "- the pods were ready [E05](evidence/E05-pods.txt)"])
    problems = check.inc4_check(p, ANSWER)
    assert any("mechanism" in x for x in problems)


def test_no_link_to_the_change_is_not_yet(tmp_path):
    p = verdict(tmp_path, claims=["- how it acts on the reads [E06](evidence/E06-services.txt)"])
    assert any("timing" in x for x in check.inc4_check(p, ANSWER))


def test_a_link_to_a_missing_file_is_not_yet(tmp_path):
    p = verdict(tmp_path, claims=["- the merge came first [E02](evidence/E02-changes-on-main.txt)",
                                  "- how it acts [E06](evidence/E06-services.txt)",
                                  "- and more [E09](evidence/E09-nothing.txt)"])
    assert any("does not exist" in x for x in check.inc4_check(p, ANSWER))


def test_no_status_line_is_not_yet(tmp_path):
    p = verdict(tmp_path, status="probably the merge")
    assert any("Status" in x for x in check.inc4_check(p, ANSWER))


def test_missing_verdict_file(tmp_path):
    assert any("does not exist" in x for x in check.inc4_check(tmp_path / "verdict.md", ANSWER))


def test_cli_mode_inc4(tmp_path, capsys):
    repo = tmp_path / "repo"
    verdict(repo / "incidents" / "INC-4")
    ans = tmp_path / "answer.json"
    ans.write_text(json.dumps(ANSWER))
    assert check.main(["inc4", "--repo", str(repo), "--inc4-answer", str(ans)]) == 0
    assert "m11 inc4: PASS" in capsys.readouterr().out
    (repo / "incidents" / "INC-4" / "verdict.md").write_text("Status: inconclusive\nChange: none\n")
    assert check.main(["inc4", "--repo", str(repo), "--inc4-answer", str(ans)]) == 1

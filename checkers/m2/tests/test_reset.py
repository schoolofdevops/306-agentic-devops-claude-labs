"""labs/m2/reset.sh --all must work from the stated start state, including a checkout with no .claude/rules."""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RESET = ROOT / "labs" / "m2" / "reset.sh"


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path, with_rules=False):
    repo = tmp_path / "repo"
    for rel, text in {
        "app/orders-api/src/health.py": "fault\n",
        "app/orders-api/tests/test_health.py": "tests\n",
        "CLAUDE.md": "# context\n",
        ".claude/settings.json": "{}\n",
    }.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    if with_rules:
        (repo / ".claude/rules").mkdir(parents=True)
        (repo / ".claude/rules/kept.md").write_text("kept\n")
    (repo / "labs/m2").mkdir(parents=True)
    shutil.copy(RESET, repo / "labs/m2/reset.sh")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "start")
    return repo


def run_reset(repo, *args):
    return subprocess.run(["bash", "labs/m2/reset.sh", *args], cwd=repo, capture_output=True, text=True)


def test_all_works_without_a_rules_folder(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "app/orders-api/src/health.py").write_text("changed\n")
    r = run_reset(repo, "--all")
    assert r.returncode == 0, r.stderr
    assert "fault back; CLAUDE.md" in r.stdout
    assert (repo / "app/orders-api/src/health.py").read_text() == "fault\n"


def test_all_removes_rules_that_are_not_on_main_and_keeps_the_others(tmp_path):
    repo = make_repo(tmp_path, with_rules=True)
    (repo / ".claude/rules/mine.md").write_text("mine\n")
    r = run_reset(repo, "--all")
    assert r.returncode == 0, r.stderr
    assert not (repo / ".claude/rules/mine.md").exists()
    assert (repo / ".claude/rules/kept.md").read_text() == "kept\n"


def test_all_removes_rules_when_main_has_no_rules_folder(tmp_path):
    repo = make_repo(tmp_path)
    (repo / ".claude/rules").mkdir(parents=True)
    (repo / ".claude/rules/mine.md").write_text("mine\n")
    r = run_reset(repo, "--all")
    assert r.returncode == 0, r.stderr
    assert not (repo / ".claude/rules/mine.md").exists()

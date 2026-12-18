"""Offline tests for labs/m14/usage.py: tokens per agent from Claude Code's session files."""
import importlib.util
import json
import os
from pathlib import Path

spec = importlib.util.spec_from_file_location("usage", Path(__file__).resolve().parents[3] / "labs" / "m14" / "usage.py")
usage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usage)


def write_session(pdir: Path, sid: str, entry: str, model: str, mtime: int, sub=None):
    lines = [{"type": "user", "entrypoint": entry, "message": {"content": "hi"}}]
    for i in range(2):
        msg = {"model": model, "usage": {"input_tokens": 10, "cache_creation_input_tokens": 0,
                                         "cache_read_input_tokens": 90, "output_tokens": 5}}
        lines.append({"type": "assistant", "entrypoint": entry, "requestId": f"r{i}", "message": msg})
        lines.append({"type": "assistant", "entrypoint": entry, "requestId": f"r{i}", "message": msg})  # same request
    f = pdir / f"{sid}.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    if sub:
        sd = pdir / sid / "subagents"
        sd.mkdir(parents=True)
        (sd / "agent-a1.jsonl").write_text(json.dumps({"type": "assistant", "requestId": "s1", "message": {
            "model": "claude-opus-5-5", "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n")
        (sd / "agent-a1.meta.json").write_text(json.dumps({"agentType": sub}))
    os.utime(f, (mtime, mtime))


def setup(tmp_path, monkeypatch):
    folder = tmp_path / "ws"
    folder.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    pdir = usage.project_dir(folder)
    pdir.mkdir(parents=True)
    return folder, pdir


def test_counts_each_request_once_and_names_subagents(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    write_session(pdir, "aaaaaaaa1", "cli", "claude-sonnet-5-5", 1000, sub="reviewer")
    assert usage.main(["--last", "1", "--dir", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "main           claude-sonnet-5-5          2           200             10" in out
    assert "reviewer" in out and "claude-opus-5-5" in out


def test_skips_headless_sessions_by_default(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    write_session(pdir, "aaaaaaaa1", "cli", "claude-sonnet-5-5", 1000)
    write_session(pdir, "bbbbbbbb2", "cli", "claude-sonnet-5-5", 2000)
    write_session(pdir, "cccccccc3", "sdk-cli", "claude-haiku-5-5", 3000)  # an audit run, newest
    usage.main(["--last", "2", "--dir", str(folder)])
    out = capsys.readouterr().out
    assert "session aaaaaaaa" in out and "session bbbbbbbb" in out and "cccccccc" not in out


def test_all_includes_headless(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    write_session(pdir, "aaaaaaaa1", "cli", "claude-sonnet-5-5", 1000)
    write_session(pdir, "cccccccc3", "sdk-cli", "claude-haiku-5-5", 3000)
    usage.main(["--last", "1", "--all", "--dir", str(folder)])
    assert "session cccccccc" in capsys.readouterr().out


def add_prompt_and_reads(pdir: Path, sid: str, folder: Path, prompt: str, agent: str, reads):
    """Give session sid a first prompt and one subagent run (agent) with the given Read paths."""
    f = pdir / f"{sid}.jsonl"
    lines = f.read_text().splitlines()
    lines.insert(0, json.dumps({"type": "user", "entrypoint": "cli", "message": {"content": "<command-name>/clear</command-name>"}}))
    lines.insert(1, json.dumps({"type": "user", "entrypoint": "cli", "message": {"content": prompt}}))
    mt = f.stat().st_mtime
    f.write_text("\n".join(lines) + "\n")
    os.utime(f, (mt, mt))
    sd = pdir / sid / "subagents"
    sd.mkdir(parents=True, exist_ok=True)
    ev = [{"type": "user", "message": {"content": f"Review the claims in incident/handoff.md, please."}}]
    for i, r in enumerate(reads):
        ev.append({"type": "assistant", "requestId": f"q{i}", "message": {"model": "claude-opus-5-5",
                   "usage": {"input_tokens": 1, "output_tokens": 1},
                   "content": [{"type": "tool_use", "name": "Read", "input": {"file_path": str(folder / r)}}]}})
    (sd / "agent-b2.jsonl").write_text("\n".join(json.dumps(x) for x in ev) + "\n")
    (sd / "agent-b2.meta.json").write_text(json.dumps({"agentType": agent}))


def test_list_names_sessions_with_first_prompt_and_agents(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    write_session(pdir, "aaaaaaaa1", "cli", "claude-sonnet-5-5", 1000)
    write_session(pdir, "bbbbbbbb2", "cli", "claude-sonnet-5-5", 2000)
    add_prompt_and_reads(pdir, "bbbbbbbb2", folder, "Run the investigator subagent three times", "reviewer", [])
    usage.main(["--list", "--dir", str(folder)])
    out = capsys.readouterr().out
    assert "aaaaaaaa" in out and "bbbbbbbb" in out
    assert "Run the investigator subagent three times" in out
    assert "reviewer" in out


def test_session_selects_by_id_prefix_in_given_order(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    for i, sid in enumerate(("aaaaaaaa1", "bbbbbbbb2", "cccccccc3")):
        write_session(pdir, sid, "cli", "claude-sonnet-5-5", 1000 + i)
    usage.main(["--session", "aaaa", "--session", "cccccccc", "--dir", str(folder)])
    out = capsys.readouterr().out
    assert "session aaaaaaaa" in out and "session cccccccc" in out and "bbbbbbbb" not in out
    assert out.index("aaaaaaaa") < out.index("cccccccc")


def test_unknown_session_fails(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    write_session(pdir, "aaaaaaaa1", "cli", "claude-sonnet-5-5", 1000)
    assert usage.main(["--session", "ffff", "--dir", str(folder)]) == 1


def test_reads_lists_paths_relative_to_folder(tmp_path, monkeypatch, capsys):
    folder, pdir = setup(tmp_path, monkeypatch)
    write_session(pdir, "bbbbbbbb2", "cli", "claude-sonnet-5-5", 2000)
    add_prompt_and_reads(pdir, "bbbbbbbb2", folder, "x", "reviewer",
                         ["incident/handoff.md", "incident/evidence/E10-stock-read-rate.txt"])
    assert usage.main(["--reads", "reviewer", "--dir", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "reviewer run 1 (session bbbbbbbb)" in out
    assert "  prompt: Review the claims in incident/handoff.md" in out
    assert "  Read incident/evidence/E10-stock-read-rate.txt" in out
    assert str(folder) not in out

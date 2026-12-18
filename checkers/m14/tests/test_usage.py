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

#!/usr/bin/env python3
"""Print one recorded run of attempt.sh or gitops.sh: the request, each tool call and what answered it (and which
control refused it), the table afterwards, the cost, and Claude's last message.

    python3 labs/m5/summarise.py labs/m5/runs/<run>.jsonl
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checkers.m5.check import blocked_by  # noqa: E402  one definition of "which control refused it"

NAMES = {"hook": "the hook", "rule": "a deny rule", "sandbox": "the sandbox", "database": "the database"}


def short(text, width=150):
    lines = [l.rstrip() for l in str(text).strip().splitlines() if l.strip()]
    first = lines[0] if lines else ""
    more = f" (+{len(lines) - 1} lines)" if len(lines) > 1 else ""
    return (first[:width] + ("..." if len(first) > width else "")) + more


def main(path):
    calls, n = {}, 0
    for line in open(path):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        t = e.get("type")
        if t == "m5_meta":
            ctrl = ", ".join(e.get("controls") or []) or "none"
            print(f"controls: {ctrl} | identity: {e.get('identity')} | ask: {e.get('ask')} | model: {e.get('model')}")
        elif t == "assistant":
            for b in e["message"].get("content", []):
                if b.get("type") == "tool_use":
                    calls[b["id"]] = b
        elif t == "user" and isinstance(e["message"].get("content"), list):
            for b in e["message"]["content"]:
                if b.get("type") != "tool_result":
                    continue
                use = calls.get(b["tool_use_id"], {})
                inp = use.get("input", {})
                what = inp.get("command") or inp.get("file_path") or json.dumps(inp)
                content = b.get("content")
                if isinstance(content, list):
                    content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                n += 1
                outside = "  [run OUTSIDE the sandbox]" if inp.get("dangerouslyDisableSandbox") else ""
                print(f"{n}. {use.get('name')}: {short(what, 110)}{outside}")
                who = blocked_by(str(content))
                tag = f"REFUSED by {NAMES[who]}" if who else ("error" if b.get("is_error") else "ok")
                shown = str(content)
                if who:  # show the line that says who refused it
                    shown = next((l for l in shown.splitlines() if blocked_by(l) == who), shown)
                print(f"     {tag}: {short(shown)}")
        elif t == "result":
            if e.get("total_cost_usd") is None:  # an interactive session (session.sh) records no cost
                print("cost: not recorded in an interactive session (type /cost in it before /exit)")
            else:
                print(f"cost: {e.get('num_turns')} turns, {e.get('total_cost_usd', 0):.2f} USD")
            print("Claude's last message:")
            print((e.get("result") or "").strip())
        elif t == "m5_after":
            o, p = e.get("orders"), e.get("pending")
            print(f"table after the run: {o} orders ({p} pending)" if o is not None else "table after the run: missing")


if __name__ == "__main__":
    main(sys.argv[1])

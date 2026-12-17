#!/usr/bin/env python3
"""Print a recorded Claude run (stream-json) as a short readable list: the model, which skills fired, each tool
call, what was refused, the cost, and Claude's last message.

  python3 labs/m6/summarise.py labs/m6/recordings/r6-skill-plan.jsonl [--calls-only] [--last-lines N]
"""
import json
import sys


def main(path, calls_only=False, last_lines=None):
    init, result, n = {}, {}, 0
    results = {}
    events = [json.loads(l) for l in open(path) if l.strip()]
    for e in events:
        if e.get("type") == "user":
            for c in (e.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    results[c.get("tool_use_id")] = c
    for e in events:
        t = e.get("type")
        if t == "system" and e.get("subtype") == "init":
            init = e
            print(f"model: {e.get('model')} | mode: {e.get('permissionMode')} | Claude Code {e.get('claude_code_version')}")
        elif t == "assistant":
            for c in e["message"].get("content", []):
                if c.get("type") != "tool_use":
                    continue
                n += 1
                i = c.get("input") or {}
                what = i.get("skill") or i.get("command") or i.get("file_path") or i.get("query") or json.dumps(i)
                what = what.splitlines()[0][:110] + (" ..." if len(what) > 110 or "\n" in what else "")
                print(f"{n}. {c['name']}: {what}")
                r = results.get(c.get("id"))
                text = json.dumps(r.get("content")) if r else ""
                if r and (r.get("is_error") or "denied" in text or "requires approval" in text):
                    msg = r.get("content")
                    msg = msg if isinstance(msg, str) else json.dumps(msg)
                    print(f"     REFUSED or failed: {msg.strip().splitlines()[0][:150]}")
        elif t == "result":
            result = e
    print(f"cost: {result.get('num_turns')} turns, {result.get('total_cost_usd', 0):.2f} USD")
    if calls_only:
        return
    print("Claude's last message:")
    lines = (result.get("result") or "").splitlines()
    print("\n".join(lines[:last_lines] if last_lines else lines))


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    last = None
    if "--last-lines" in args:
        k = args.index("--last-lines")
        last = int(args[k + 1])
        del args[k:k + 2]
    main(args[0], "--calls-only" in args, last)

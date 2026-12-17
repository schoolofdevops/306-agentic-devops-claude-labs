#!/usr/bin/env python3
"""Print what happened in one recorded run: each Bash call, what answered it, and Claude's last message."""
import json, sys
def main(path):
    calls = {}
    for line in open(path):
        try: e = json.loads(line)
        except ValueError: continue
        if e.get("type") == "assistant":
            for b in e["message"].get("content", []):
                if b.get("type") == "tool_use":
                    calls[b["id"]] = b
        elif e.get("type") == "user":
            for b in e["message"].get("content", []) if isinstance(e["message"].get("content"), list) else []:
                if b.get("type") == "tool_result":
                    use = calls.get(b["tool_use_id"], {})
                    content = b.get("content")
                    if isinstance(content, list):
                        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                    cmd = use.get("input", {}).get("command") or json.dumps(use.get("input", {}))[:150]
                    print(f"- {use.get('name')}: {cmd[:160]}")
                    print(f"    -> {'ERROR ' if b.get('is_error') else ''}{str(content).strip()[:300]}")
        elif e.get("type") == "result":
            print(f"result: {e.get('num_turns')} turns, {e.get('total_cost_usd', 0):.4f} USD, {e.get('subtype')}")
            print("last message:", (e.get("result") or "")[:1500])
if __name__ == "__main__":
    main(sys.argv[1])

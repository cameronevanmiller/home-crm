"""Stage 3 done-criteria: run 20 real-ish requests through the agent
and score how many it gets right. Run with:

    .venv/bin/python -m tests.eval_requests

Each case is (profile, message, expected_tool_or_None, keyword_or_None).
expected_tool=None means "any read tool is fine" (a question, not an
action). keyword, if set, must show up in the tool call's arguments.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import agent  # noqa: E402

CASES = [
    ("Cam", "Lorna has the dentist Thursday at 3pm", "add_event", "dentist"),
    ("Cam", "We're out of eggs", "add_item", "egg"),
    ("Lorna", "Add milk to the grocery list", "add_item", "milk"),
    ("Lorna", "What's on my to-do list?", None, None),
    ("Cam", "What's coming up this week?", None, None),
    ("Cam", "Remind me to call the plumber", "add_item", "plumber"),
    ("Lorna", "Schedule a haircut for me next Tuesday at 10am", "add_event", "haircut"),
    ("Cam", "Add 'pick up dry cleaning' to my to-do list", "add_item", "dry cleaning"),
    ("Lorna", "Mark eggs as done on the groceries list", "complete_item", "egg"),
    ("Cam", "What's on the grocery list?", None, None),
    ("Lorna", "Put a dentist appointment for Cam on Friday at 9am", "add_event", "dentist"),
    ("Cam", "We need paper towels", "add_item", "paper towel"),
    ("Lorna", "Add 'book flights' to our to-do list, assign it to Cam", "add_item", "flight"),
    ("Cam", "Check off 'call the plumber' from the to-do list", "complete_item", "plumber"),
    ("Lorna", "What does Cam have on his calendar?", None, None),
    ("Cam", "Set up a reminder for trash day this Tuesday morning", "add_event", "trash"),
    ("Lorna", "Add swim lessons for the kids on Saturday at 11am", "add_event", "swim"),
    ("Cam", "We're low on coffee", "add_item", "coffee"),
    ("Lorna", "What's assigned to me right now?", None, None),
    ("Cam", "Cross 'pick up dry cleaning' off my list", "complete_item", "dry cleaning"),
]


def values_text(tool_calls):
    return json.dumps(tool_calls).lower()


def score_case(profile, message, expected_tool, keyword):
    start = time.time()
    reply, _history, usage = agent.run_agent_turn(profile, message)
    elapsed = time.time() - start

    tool_calls = usage.get("tool_calls", [])
    called_tools = [c["name"] for c in tool_calls]

    if expected_tool is None:
        ok = len(called_tools) > 0 or bool(reply.strip())
    else:
        ok = expected_tool in called_tools
        if ok and keyword:
            ok = keyword.lower() in values_text(tool_calls)

    return {
        "profile": profile,
        "message": message,
        "expected_tool": expected_tool,
        "called_tools": called_tools,
        "reply": reply,
        "ok": ok,
        "seconds": round(elapsed, 1),
        "prompt_tokens": usage.get("prompt_tokens"),
        "response_tokens": usage.get("response_tokens"),
    }


def main():
    # fresh database for a clean, repeatable run
    from app.db import DB_PATH, init_db

    if DB_PATH.exists():
        DB_PATH.unlink()
    init_db()

    results = []
    for profile, message, expected_tool, keyword in CASES:
        r = score_case(profile, message, expected_tool, keyword)
        results.append(r)
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"[{mark}] ({r['seconds']}s) {profile}: {message!r} -> {r['called_tools']}")
        if not r["ok"]:
            print(f"       reply: {r['reply']!r}")

    passed = sum(r["ok"] for r in results)
    total_prompt = sum(r["prompt_tokens"] or 0 for r in results)
    total_response = sum(r["response_tokens"] or 0 for r in results)

    print(f"\n{passed}/{len(results)} passed")
    print(f"tokens: {total_prompt} prompt, {total_response} response, "
          f"{(total_prompt + total_response) / len(results):.0f} avg per request")

    out_path = Path(__file__).parent / "results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"full results written to {out_path}")


if __name__ == "__main__":
    main()

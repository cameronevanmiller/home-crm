"""Stage 3 done-criteria: run 37 real-ish requests through the agent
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
    # edit / delete -- these act on events created by the cases above
    ("Lorna", "Move my haircut to 11am instead", "update_event", "11:00"),
    ("Cam", "Lorna's dentist got moved to Friday at 2pm", "update_event", "14:00"),
    ("Lorna", "Swim lessons are at the Y, can you add that to the event?", "update_event", "location"),
    ("Cam", "Cancel the swim lessons", "delete_event", None),
    ("Lorna", "Delete trash day from the calendar", "delete_event", None),
    # list editing
    ("Cam", "Take paper towels off the grocery list", "delete_item", "paper towel"),
    ("Lorna", "Actually uncheck eggs, we still need them", "update_item", "egg"),
    ("Cam", "Change coffee to decaf coffee on the grocery list", "update_item", "decaf"),
    ("Lorna", "Clear the finished stuff off the to-do list", "clear_completed", None),
    ("Cam", "Start a Costco list", "create_list", "costco"),
    ("Cam", "Add a big pack of batteries to the Costco list", "add_item", "costco"),
    # repeating + all-day
    ("Lorna", "Trash goes out every Tuesday at 7am, put that on the calendar", "add_event", "weekly"),
    ("Cam", "We're on vacation December 20th through the 27th", "add_event", "12-27"),
    # undo
    ("Cam", "Undo that", "undo_last_action", None),
    # web
    ("Cam", "How long should I hard boil an egg? Look it up.", "web_search", None),
    ("Lorna", "Find a simple pancake recipe and add the ingredients to the grocery list", "add_item", None),
    ("Lorna", "Undo that", "undo_last_action", None),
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
    # fresh throwaway database for a clean, repeatable run -- never
    # touches the real data/home.db the running app uses
    import tempfile

    from app import db

    db.DB_PATH = Path(tempfile.mkdtemp()) / "eval.db"
    db.init_db()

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

"""The AI agent: turns chat messages into calls on app/tools.py.

Two "agents" are really one model with two profiles. Nothing here
stores per-person state between requests -- each turn re-reads the
database fresh, so Cam's and Lorna's profiles never drift apart.
"""
import json
from datetime import date

import httpx

from . import tools

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "qwen3.5:9b"
MAX_TOOL_ROUNDS = 4  # guardrail: a confused model can't loop forever

PROFILES = {
    "Cam": {
        "person_id": 1,
        "instructions": "You are Cam's household assistant.",
    },
    "Lorna": {
        "person_id": 2,
        "instructions": (
            "You are Lorna's household assistant. She prefers morning "
            "appointments when a time isn't specified."
        ),
    },
}

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "add_event",
            "description": "Add an event to the shared family calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "starts_at": {
                        "type": "string",
                        "description": "ISO datetime, e.g. 2026-12-18T15:00",
                    },
                    "location": {"type": "string"},
                    "assigned_to": {
                        "type": "string",
                        "description": "Name of the person this event is for, if different from the asker.",
                    },
                },
                "required": ["title", "starts_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_events",
            "description": "List upcoming events on the shared calendar.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_item",
            "description": "Add an item to a shared list, such as Groceries or To-do.",
            "parameters": {
                "type": "object",
                "properties": {
                    "list_name": {"type": "string"},
                    "text": {"type": "string"},
                    "assigned_to": {
                        "type": "string",
                        "description": "Name of the person this item is for, if different from the asker.",
                    },
                },
                "required": ["list_name", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_items",
            "description": "List the open (not done) items on a shared list.",
            "parameters": {
                "type": "object",
                "properties": {"list_name": {"type": "string"}},
                "required": ["list_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_item",
            "description": "Mark an item on a list as done, by its text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "list_name": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["list_name", "text"],
            },
        },
    },
]


def _resolve_person_id(name):
    if not name:
        return None
    people = tools.list_people()
    for p in people:
        if p["name"].lower() == name.lower():
            return p["id"]
    return None


def _resolve_list_id(name):
    lists = tools.list_lists()
    for l in lists:
        if l["name"].lower() == name.lower():
            return l["id"]
    # fall back to the first list rather than erroring on a confused model
    return lists[0]["id"] if lists else None


def _find_item_id(list_id, text):
    for item in tools.list_items(list_id):
        if item["text"].lower() == text.lower():
            return item["id"]
    return None


def _dispatch(name, args, actor_id):
    if name == "add_event":
        event_id = tools.add_event(
            title=args["title"],
            starts_at=args["starts_at"],
            created_by=actor_id,
            location=args.get("location"),
            assigned_to=_resolve_person_id(args.get("assigned_to")),
        )
        return {"ok": True, "event_id": event_id}

    if name == "list_events":
        return {"events": tools.list_events()}

    if name == "add_item":
        list_id = _resolve_list_id(args["list_name"])
        item_id = tools.add_item(
            list_id=list_id,
            text=args["text"],
            created_by=actor_id,
            assigned_to=_resolve_person_id(args.get("assigned_to")),
        )
        return {"ok": True, "item_id": item_id}

    if name == "list_items":
        list_id = _resolve_list_id(args["list_name"])
        return {"items": tools.list_items(list_id)}

    if name == "complete_item":
        list_id = _resolve_list_id(args["list_name"])
        item_id = _find_item_id(list_id, args["text"])
        if item_id is None:
            return {"ok": False, "error": f"No open item matching '{args['text']}'"}
        tools.complete_item(item_id)
        return {"ok": True}

    return {"ok": False, "error": f"Unknown tool {name}"}


def run_agent_turn(profile_name, user_message, history=None):
    """Runs one user turn through the tool-calling loop.

    Returns (reply_text, updated_history, usage) where usage has
    prompt/response token counts for logging.
    """
    profile = PROFILES[profile_name]
    actor_id = profile["person_id"]

    system = (
        f"{profile['instructions']} Today's date is {date.today().isoformat()}. "
        "Use the tools to read or change the calendar and lists -- never "
        "claim you did something without calling the matching tool. "
        "Keep replies short."
    )

    messages = [{"role": "system", "content": system}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": user_message})

    total_prompt_tokens = 0
    total_response_tokens = 0
    tool_calls_made = []

    for _ in range(MAX_TOOL_ROUNDS):
        resp = httpx.post(
            OLLAMA_URL,
            json={"model": MODEL, "messages": messages, "tools": TOOL_SPECS, "stream": False},
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        total_prompt_tokens += data.get("prompt_eval_count", 0)
        total_response_tokens += data.get("eval_count", 0)

        msg = data["message"]
        messages.append(msg)

        calls = msg.get("tool_calls") or []
        if not calls:
            reply = msg.get("content", "")
            new_history = messages[1:]  # drop the system prompt
            return reply, new_history, {
                "prompt_tokens": total_prompt_tokens,
                "response_tokens": total_response_tokens,
                "tool_calls": tool_calls_made,
            }

        for call in calls:
            fn = call["function"]
            name = fn["name"]
            args = fn["arguments"]
            if isinstance(args, str):
                args = json.loads(args)
            result = _dispatch(name, args, actor_id)
            tool_calls_made.append({"name": name, "args": args})
            messages.append(
                {
                    "role": "tool",
                    "content": json.dumps(result, default=str),
                }
            )

    # Ran out of rounds -- guardrail tripped.
    reply = "Sorry, I'm having trouble with that one -- can you rephrase?"
    new_history = messages[1:]
    return reply, new_history, {
        "prompt_tokens": total_prompt_tokens,
        "response_tokens": total_response_tokens,
        "tool_calls": tool_calls_made,
        "guardrail_tripped": True,
    }

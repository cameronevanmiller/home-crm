import calendar as calendar_mod
from datetime import date as date_cls
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import agent, gcal, ics, tools
from .db import init_db

BASE_DIR = Path(__file__).parent.parent

app = FastAPI(title="Home CRM")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


def _fmt_time(dt):
    return dt.strftime("%-I:%M %p").replace(":00 ", " ")


def when(e):
    """Human-readable time for an event (or one occurrence of it)."""
    s = datetime.fromisoformat(e["starts_at"])
    end = datetime.fromisoformat(e["ends_at"]) if e.get("ends_at") else None
    if e.get("all_day"):
        text = s.strftime("%a %b %-d")
        if end and end.date() > s.date():
            text += " – " + end.strftime("%a %b %-d")
        return text + " (all day)"
    text = s.strftime("%a %b %-d, ") + _fmt_time(s)
    if end and end > s:
        text += " – " + (_fmt_time(end) if end.date() == s.date() else end.strftime("%a %b %-d, ") + _fmt_time(end))
    return text


REPEAT_LABELS = {"daily": "every day", "weekly": "every week", "monthly": "every month", "yearly": "every year"}


def repeats(e):
    label = REPEAT_LABELS.get(e.get("recurrence"))
    if not label:
        return ""
    if e.get("recur_until"):
        label += " until " + date_cls.fromisoformat(e["recur_until"][:10]).strftime("%b %-d, %Y")
    return label


templates.env.filters["when"] = when
# cache-buster: pages request the stylesheet by its modification time, so
# phones fetch the new one as soon as it changes
templates.env.globals["css_version"] = lambda: int((BASE_DIR / "static" / "style.css").stat().st_mtime)
templates.env.filters["repeats"] = repeats
templates.env.filters["clock"] = lambda iso: _fmt_time(datetime.fromisoformat(iso))


def _safe_back(back):
    """Only redirect to paths on this site."""
    return back if back and back.startswith("/") and not back.startswith("//") else "/"


def _event_form_values(title, starts_at, ends_at, all_day, location, notes, assigned_to, recurrence, recur_until):
    """Normalizes the add/edit event form into column values."""
    all_day = bool(all_day)
    start = datetime.fromisoformat(starts_at)
    end = datetime.fromisoformat(ends_at) if ends_at else None
    if all_day:
        start = start.replace(hour=0, minute=0)
        end = end.replace(hour=0, minute=0) if end else None
    if end and end < start:
        end = None
    return {
        "title": title.strip(),
        "starts_at": start.isoformat(timespec="minutes"),
        "ends_at": end.isoformat(timespec="minutes") if end else None,
        "all_day": 1 if all_day else 0,
        "location": location.strip() or None,
        "notes": notes.strip() or None,
        "assigned_to": int(assigned_to) if assigned_to else None,
        "recurrence": recurrence if recurrence in tools.RECURRENCES else None,
        "recur_until": (recur_until or None) if recurrence in tools.RECURRENCES else None,
    }


@app.on_event("startup")
def startup():
    init_db()
    gcal.start_background()


@app.get("/sync/status")
def sync_status():
    return gcal.status()


@app.get("/")
def home(request: Request):
    return templates.TemplateResponse(
        "home.html",
        {
            "request": request,
            "active_tab": "home",
            "people": tools.list_people(),
            "events": tools.list_events(starred_only=True),
            "lists": tools.list_lists(),
            "items_by_list": {l["id"]: tools.list_items(l["id"]) for l in tools.list_lists()},
        },
    )


@app.post("/events/add")
def add_event(
    title: str = Form(...),
    starts_at: str = Form(...),
    created_by: int = Form(...),
    assigned_to: str = Form(""),
    location: str = Form(""),
    notes: str = Form(""),
    ends_at: str = Form(""),
    all_day: str = Form(""),
    recurrence: str = Form(""),
    recur_until: str = Form(""),
    starred: str = Form(""),
):
    values = _event_form_values(title, starts_at, ends_at, all_day, location, notes,
                                assigned_to, recurrence, recur_until)
    tools.add_event(created_by=created_by, starred=bool(starred), **values)
    return RedirectResponse("/", status_code=303)


@app.get("/events/{event_id}/edit")
def edit_event_page(request: Request, event_id: int, back: str = Query("/")):
    event = tools.get_event_full(event_id)
    if event is None:
        return RedirectResponse(_safe_back(back), status_code=303)
    return templates.TemplateResponse(
        "event_edit.html",
        {
            "request": request,
            "active_tab": "calendar",
            "e": event,
            "people": tools.list_people(),
            "back": _safe_back(back),
        },
    )


@app.post("/events/{event_id}/edit")
def edit_event(
    event_id: int,
    title: str = Form(...),
    starts_at: str = Form(...),
    assigned_to: str = Form(""),
    location: str = Form(""),
    notes: str = Form(""),
    ends_at: str = Form(""),
    all_day: str = Form(""),
    recurrence: str = Form(""),
    recur_until: str = Form(""),
    starred: str = Form(""),
    back: str = Form("/"),
):
    values = _event_form_values(title, starts_at, ends_at, all_day, location, notes,
                                assigned_to, recurrence, recur_until)
    tools.update_event(event_id, **values)
    tools.set_starred(event_id, bool(starred))
    return RedirectResponse(_safe_back(back), status_code=303)


@app.post("/events/{event_id}/star")
def star_event(event_id: int, starred: str = Form(""), back: str = Form("/")):
    tools.set_starred(event_id, bool(starred))
    return RedirectResponse(_safe_back(back), status_code=303)


@app.post("/events/{event_id}/delete")
def delete_event(event_id: int, back: str = Form("/")):
    tools.delete_event(event_id)
    return RedirectResponse(_safe_back(back), status_code=303)


@app.post("/items/add")
def add_item(
    list_id: int = Form(...),
    text: str = Form(...),
    created_by: int = Form(...),
    assigned_to: str = Form(""),
):
    tools.add_item(
        list_id=list_id,
        text=text,
        created_by=created_by,
        assigned_to=int(assigned_to) if assigned_to else None,
    )
    return RedirectResponse("/", status_code=303)


@app.post("/items/{item_id}/toggle")
def toggle_item(item_id: int, done: int = Form(...)):
    tools.complete_item(item_id, done=bool(done))
    return RedirectResponse("/", status_code=303)


@app.post("/items/{item_id}/delete")
def delete_item(item_id: int):
    tools.delete_item(item_id)
    return RedirectResponse("/", status_code=303)


def _events_by_day(start, end):
    """{date: [occurrences]} for start..end, with repeats expanded and
    multi-day events listed on every day they cover."""
    events_by_day = {}
    for e in tools.events_between(start, end):
        first = datetime.fromisoformat(e["starts_at"]).date()
        last = datetime.fromisoformat(e["ends_at"]).date() if e.get("ends_at") else first
        d = max(first, start)
        while d <= min(last, end):
            events_by_day.setdefault(d, []).append({**e, "continues": d != first})
            d += timedelta(days=1)
    for day in events_by_day:
        # all-day first, then by time
        events_by_day[day].sort(key=lambda e: (not e.get("all_day"), not e["continues"], e["starts_at"]))
    return events_by_day


@app.get("/calendar")
def calendar_view(request: Request, year: int = None, month: int = None):
    today = date_cls.today()
    year = year or today.year
    month = month or today.month

    cal = calendar_mod.Calendar(firstweekday=6)  # weeks start Sunday
    month_weeks = cal.monthdatescalendar(year, month)
    events_by_day = _events_by_day(month_weeks[0][0], month_weeks[-1][-1])

    weeks = []
    for week in month_weeks:
        weeks.append([
            {
                "date": d,
                "date_iso": d.isoformat(),
                "in_month": d.month == month,
                "is_today": d == today,
                "events": events_by_day.get(d, []),
            }
            for d in week
        ])

    prev_month = (month - 1) or 12
    prev_year = year - 1 if month == 1 else year
    next_month = (month % 12) + 1
    next_year = year + 1 if month == 12 else year

    return templates.TemplateResponse(
        "calendar.html",
        {
            "request": request,
            "active_tab": "calendar",
            "weeks": weeks,
            "month_name": calendar_mod.month_name[month],
            "year": year,
            "prev_year": prev_year,
            "prev_month": prev_month,
            "next_year": next_year,
            "next_month": next_month,
            "sync": gcal.status(),
        },
    )


@app.get("/calendar.ics")
def calendar_feed(person: str = Query(None)):
    """Subscribable calendar feed. ?person=Cam limits it to events for
    (or created by, when unassigned) that person."""
    events = tools.list_events(upcoming_only=False)
    name = "Home CRM"
    if person:
        events = [e for e in events
                  if (e.get("assigned_to_name") or e.get("created_by_name") or "").lower() == person.lower()]
        name += f" – {person}"
    return Response(
        ics.build_calendar(events, name=name),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="home-crm.ics"', "Cache-Control": "no-cache"},
    )


@app.get("/calendar/subscribe")
def calendar_subscribe(request: Request):
    host = request.headers.get("host", "localhost:8000")
    return templates.TemplateResponse(
        "subscribe.html",
        {
            "request": request,
            "active_tab": "calendar",
            "host": host,
            "people": [p["name"] for p in tools.list_people()],
            "on_tailscale": host.startswith("100."),
        },
    )


@app.get("/calendar/day")
def calendar_day(request: Request, date: str = Query(None)):
    day = date_cls.fromisoformat(date) if date else date_cls.today()
    events = _events_by_day(day, day).get(day, [])

    return templates.TemplateResponse(
        "day.html",
        {
            "request": request,
            "active_tab": "calendar",
            "day": day,
            "day_iso": day.isoformat(),
            "events": events,
            "prev_date": (day - timedelta(days=1)).isoformat(),
            "next_date": (day + timedelta(days=1)).isoformat(),
            "month_date": day.isoformat(),
        },
    )


@app.get("/agent")
def agent_page(request: Request):
    return templates.TemplateResponse(
        "chat.html",
        {"request": request, "active_tab": "agent", "profiles": list(agent.PROFILES.keys())},
    )


class ChatRequest(BaseModel):
    profile: str
    message: str


# How much past conversation the model sees each turn. More = better memory
# but slower replies on the Mac mini; the full chat is still saved and shown.
MODEL_CONTEXT_MESSAGES = 20
# Cap on what's stored per profile, so the chats table can't grow forever.
STORED_MESSAGES = 400


def _recent_turns(history, limit):
    """Last `limit` messages, trimmed to start on a user message so a
    tool result is never separated from the tool call that produced it."""
    recent = history[-limit:]
    while recent and recent[0].get("role") != "user":
        recent = recent[1:]
    return recent


SAVED_TOOL_CHARS = 1200


def _compact(message):
    """Shortens big tool results (web pages, long lists) before saving, so
    later turns stay fast. The model already used the full text this turn."""
    content = message.get("content") or ""
    if message.get("role") == "tool" and len(content) > SAVED_TOOL_CHARS:
        return {**message, "content": content[:SAVED_TOOL_CHARS] + " ...(trimmed)"}
    return message


def _visible(history):
    """Just the bubbles a person sees: their messages and the agent's replies."""
    return [
        {"role": m["role"], "content": m["content"]}
        for m in history
        if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()
    ]


@app.get("/chat/history")
def chat_history(profile: str):
    if profile not in agent.PROFILES:
        return {"messages": []}
    return {"messages": _visible(tools.get_chat(profile))}


@app.post("/chat/clear")
def chat_clear(profile: str = Form(...)):
    tools.clear_chat(profile)
    return {"ok": True}


@app.post("/chat")
def chat(req: ChatRequest):
    saved = tools.get_chat(req.profile)
    context = _recent_turns(saved, MODEL_CONTEXT_MESSAGES)
    reply, new_context, usage = agent.run_agent_turn(req.profile, req.message, context)
    # new_context = context + this turn; append only this turn to the full log
    this_turn = [_compact(m) for m in new_context[len(context):]]
    tools.save_chat(req.profile, _recent_turns(saved + this_turn, STORED_MESSAGES))
    return {"reply": reply, "usage": usage}

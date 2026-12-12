import calendar as calendar_mod
from datetime import date as date_cls
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import agent, tools
from .db import init_db

BASE_DIR = Path(__file__).parent.parent

app = FastAPI(title="Home CRM")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.on_event("startup")
def startup():
    init_db()


@app.get("/")
def home(request: Request):
    return templates.TemplateResponse(
        "home.html",
        {
            "request": request,
            "active_tab": "home",
            "people": tools.list_people(),
            "events": tools.list_events(),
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
):
    tools.add_event(
        title=title,
        starts_at=starts_at,
        created_by=created_by,
        assigned_to=int(assigned_to) if assigned_to else None,
        location=location or None,
        notes=notes or None,
    )
    return RedirectResponse("/", status_code=303)


@app.post("/events/{event_id}/delete")
def delete_event(event_id: int):
    tools.delete_event(event_id)
    return RedirectResponse("/", status_code=303)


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


def _events_by_day():
    events_by_day = {}
    for e in tools.list_events(upcoming_only=False):
        day = datetime.fromisoformat(e["starts_at"]).date()
        events_by_day.setdefault(day, []).append(e)
    for day in events_by_day:
        events_by_day[day].sort(key=lambda e: e["starts_at"])
    return events_by_day


@app.get("/calendar")
def calendar_view(request: Request, year: int = None, month: int = None):
    today = date_cls.today()
    year = year or today.year
    month = month or today.month

    events_by_day = _events_by_day()

    cal = calendar_mod.Calendar(firstweekday=6)  # weeks start Sunday
    weeks = []
    for week in cal.monthdatescalendar(year, month):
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
        },
    )


@app.get("/calendar/day")
def calendar_day(request: Request, date: str = Query(None)):
    day = date_cls.fromisoformat(date) if date else date_cls.today()
    events = _events_by_day().get(day, [])

    return templates.TemplateResponse(
        "day.html",
        {
            "request": request,
            "active_tab": "calendar",
            "day": day,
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
    history: list = []


@app.post("/chat")
def chat(req: ChatRequest):
    reply, history, usage = agent.run_agent_turn(req.profile, req.message, req.history)
    return {"reply": reply, "history": history, "usage": usage}

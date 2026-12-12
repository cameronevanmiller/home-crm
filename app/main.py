from pathlib import Path

from fastapi import FastAPI, Form, Request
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


@app.get("/agent")
def agent_page(request: Request):
    return templates.TemplateResponse(
        "chat.html",
        {"request": request, "profiles": list(agent.PROFILES.keys())},
    )


class ChatRequest(BaseModel):
    profile: str
    message: str
    history: list = []


@app.post("/chat")
def chat(req: ChatRequest):
    reply, history, usage = agent.run_agent_turn(req.profile, req.message, req.history)
    return {"reply": reply, "history": history, "usage": usage}

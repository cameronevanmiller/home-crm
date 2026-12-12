# Home CRM

A self-hosted family calendar + lists app, built to later run alongside
a local AI agent. See `Self-hosted family assistant plan.md` for the
full plan this implements.

## What's here (Stage 1 + 2)

- **Ollama**, running locally with `qwen3.5:9b` pulled (and `qwen3.5:4b`
  as a budget fallback). Confirmed: ~55 tokens/sec and clean structured
  tool calls on this machine.
- **The app**: FastAPI + SQLite, in `app/`. One shared database for
  people, events, lists and items — no AI wired in yet, just hand-entry
  forms. `app/tools.py` is the *only* code that touches the database;
  the agent (Stage 3) will call these same functions as its tools.

## Running it locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Then open http://localhost:8000. The SQLite file lands in `data/home.db`
(gitignored — it's local state, not code).

## Moving to the Mac mini

This whole folder is self-contained and has no hardcoded paths, so
"downloading it to the Mac mini" is just:

1. Copy the folder over (e.g. `git clone`/`rsync`/AirDrop) — everything
   needed is in this repo except the `.venv/` and `data/` directories,
   which are gitignored and regenerate on first run.
2. Install [Ollama](https://ollama.com) on the Mac mini, then
   `ollama pull qwen3.5:9b` (re-run the Stage 1 speed/tool-calling
   checks there — an M4 mini with 16 GB will be slower than this
   machine, so confirm it's still fast enough before relying on it).
3. On the Mac mini: `python3 -m venv .venv && .venv/bin/pip install -r
   requirements.txt`, then run the same uvicorn command.
4. For "always on," either `brew services start ollama` + a `launchd`
   plist for uvicorn, or wrap both in Docker later — not needed yet.

## Status

- [x] Stage 1 — local model installed and tested
- [x] Stage 2 — shared database + hand-entry app working
- [ ] Stage 3 — wire the model to `app/tools.py` as tool calls, add
      Cam/Lorna profiles, score against 20 real requests
- [ ] Stage 4 — confirm Mac mini as the always-on host
- [ ] Stage 5 — fridge tablet
- [ ] Stage 6 — polish (ics feed, notifications, voice)

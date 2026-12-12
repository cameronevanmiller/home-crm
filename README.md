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
.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Then open http://localhost:8000 on this machine. The SQLite file lands
in `data/home.db` (gitignored — it's local state, not code).

`--host 0.0.0.0` (instead of the default `127.0.0.1`) is what makes it
reachable from your phone — see below.

## Using it from your phone

The Mac and your phone just need to be on the **same Wi-Fi**. The Mac
runs the app and the model; the phone is only a browser pointed at it
— nothing to install.

1. Find the Mac's LAN IP: `ipconfig getifaddr en0` (this machine is
   currently `192.168.1.98`, but it can change — Wi-Fi routers often
   reassign it, so re-run that command if the page stops loading).
2. Make sure uvicorn is running with `--host 0.0.0.0` (see above), and
   that macOS's firewall isn't blocking it (System Settings > Network
   > Firewall; it's currently off on this machine).
3. On your phone, browse to `http://192.168.1.98:8000/` for the lists
   and calendar, or `http://192.168.1.98:8000/agent` for the chat —
   tap Cam or Lorna, then type things like "we're out of eggs."
4. Bookmark it or add it to your phone's home screen ("Add to Home
   Screen" in Safari / "Add to Home screen" in Chrome) so it behaves
   like a small app icon instead of a browser tab.

This only works while you're home on the same network and the Mac is
awake with the server running — there's no internet exposure here,
which is the point for a first prototype.

## Using it away from home (grocery store, etc.)

[Tailscale](https://tailscale.com) is installed and signed in on this
Mac and on Cam's iPhone — it's a free VPN that puts both devices on
one private network, so the phone can reach the Mac over cell data
without any port forwarding or public exposure. Only devices logged
into the same Tailscale account can reach it.

- The Mac's Tailscale IP is `100.117.165.73` (stable — doesn't change
  like the LAN IP does). Check it any time with:
  `/Applications/Tailscale.app/Contents/MacOS/Tailscale ip -4`
- From the grocery store, browse to `http://100.117.165.73:8000/` —
  same page, same live SQLite data, no caching involved. This needs
  the phone to have Tailscale running (it reconnects automatically in
  the background) and the Mac to be awake with uvicorn running.
- To add Lorna's phone: install Tailscale on her phone and sign into
  the *same account* (or invite her as a separate user from the
  Tailscale admin console at login.tailscale.com if you'd rather she
  have her own login).
- This gives live access, not a true offline cache — if the Mac is
  asleep or has no internet, the page won't load. A "last known good"
  cache for zero-signal situations would be a separate, bigger piece
  of work (a service worker + a sync strategy for changes made while
  offline) — not built, since Tailscale covers the normal case of
  "I have cell signal but I'm not on home Wi-Fi."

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
- [x] Stage 3 — agent wired up (`app/agent.py`), Cam/Lorna profiles,
      20/20 on `tests/eval_requests.py` (see `tests/results.json`)
- [ ] Stage 4 — confirm Mac mini as the always-on host
- [ ] Stage 5 — fridge tablet
- [ ] Stage 6 — polish (ics feed, notifications, voice)

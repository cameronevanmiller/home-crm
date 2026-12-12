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
4. Add it to your home screen for quick, app-like access (see below).

## Making it feel like an app on your iPhone

The pages now carry a web app manifest and icon (`static/manifest.json`,
`static/icon-*.png`, included via `templates/_pwa_meta.html`), so Safari
can install it as a proper home-screen icon instead of just bookmarking
a browser tab:

1. Open the site in **Safari** on your iPhone (must be Safari, not
   Chrome, for this to work on iOS) — either the home page or `/agent`,
   whichever you want the icon to land on.
2. Tap the **Share** button (square with an arrow, bottom of the screen).
3. Scroll down and tap **"Add to Home Screen."**
4. It'll show the blue house icon and the name "Home" — tap **Add**.

That icon now opens full-screen with no Safari address bar or browser
chrome, like a real app, and opens straight to whichever page you added
it from. You can repeat this once for the main lists/calendar page and
again for `/agent` if you want two separate icons — one for browsing,
one for quick chat.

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

The code is now on GitHub at
[cameronevanmiller/home-crm](https://github.com/cameronevanmiller/home-crm),
so moving to the Mac mini is:

```bash
git clone git@github.com:cameronevanmiller/home-crm.git
cd home-crm
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
brew install ollama
brew services start ollama
ollama pull qwen3.5:9b   # re-check Stage 1's speed/tool-calling numbers here --
                         # an M4 mini with 16 GB will be slower than the laptop
bash deploy/install_launchd.sh
```

That last step is what makes it **always on**: `deploy/install_launchd.sh`
installs a `launchd` LaunchAgent (`com.homecrm.server`) that starts the
app at login and restarts it automatically if it ever crashes — tested
here by hard-killing the server process and watching it come back
within a few seconds. Combined with `brew services start ollama`
(which already installs its own LaunchAgent), both halves of the app
now survive reboots and don't depend on a terminal window staying
open.

Useful commands on whichever machine is running it:

```bash
launchctl list | grep homecrm                                    # check it's running
tail -f logs/server.log                                          # watch logs
launchctl unload ~/Library/LaunchAgents/com.homecrm.server.plist  # stop it
launchctl load -w ~/Library/LaunchAgents/com.homecrm.server.plist # start it again
```

On this MacBook Pro (the prototyping machine), the launchd service has
been removed again — it's not meant to be the always-on host.

## Status

- [x] Stage 1 — local model installed and tested
- [x] Stage 2 — shared database + hand-entry app working
- [x] Stage 3 — agent wired up (`app/agent.py`), Cam/Lorna profiles,
      20/20 on `tests/eval_requests.py` (see `tests/results.json`)
- [x] Stage 4 — launchd service + `brew services` written and tested
      (crash-restart verified); ready to run on the Mac mini, not yet
      moved there
- [ ] Stage 5 — fridge tablet
- [ ] Stage 6 — polish (ics feed, notifications, voice)

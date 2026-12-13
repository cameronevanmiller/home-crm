# Moving Home CRM to the Mac mini

This file is written so you can hand it directly to Claude Code running
on the Mac mini (e.g. "read MAC_MINI_SETUP.md and do it") and have it
execute the move, or follow it yourself step by step in Terminal.

## Context

`home-crm` was prototyped on Cam's MacBook Pro and is now being moved
to the Mac mini so it can run 24/7 (the laptop gets closed; the mini
doesn't). The repo is public at
https://github.com/cameronevanmiller/home-crm — no GitHub login needed
to clone it.

Everything needed is in the repo except two gitignored directories that
regenerate on first run: `.venv/` (Python packages) and `data/` (the
SQLite database, which will start fresh and empty on the mini unless
you also copy over `data/home.db` from the laptop if you want to keep
existing events/list items).

## Steps

1. **Homebrew**, if not already installed:
   ```bash
   which brew || /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

2. **Clone the repo** into your home folder, **not** Desktop, Documents
   or Downloads — macOS privacy protection blocks launchd services from
   reading those folders, and the server will crash on start with
   `PermissionError ... pyvenv.cfg`:
   ```bash
   cd ~
   git clone https://github.com/cameronevanmiller/home-crm.git
   cd home-crm
   ```

3. **Python environment**:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

4. **Ollama + the model**:
   ```bash
   brew install ollama
   brew services start ollama
   ollama pull qwen3.5:9b
   ```
   This downloads ~7.6GB. `brew services start ollama` also installs
   its own LaunchAgent, so Ollama itself already survives reboots.

   Then build the agent's model -- the same weights with a 16k context
   window (Ollama's 4k default silently truncates long chats and web
   pages):
   ```bash
   ollama create home-crm-qwen -f deploy/Modelfile
   ```

   Optional, for reliable web search (free): create an API key at
   https://ollama.com/settings/keys (free ollama.com account) and put
   it in `secrets.env` in the project folder (gitignored):
   ```
   OLLAMA_API_KEY=...
   ```
   Search order is Ollama -> Tavily (if `TAVILY_API_KEY` is set) -> free
   no-key search. If Ollama's free allowance runs out (HTTP 402) it is
   skipped, never billed. Pages are read locally; Ollama's web_fetch is
   only used when a site blocks the local request.

5. **Verify the model is good enough on this hardware** — the Mac mini
   is slower than the laptop it was prototyped on, so don't skip this:
   ```bash
   .venv/bin/python -m tests.eval_requests
   ```
   Expect close to 20/20 passed (matches the laptop's result). If it's
   noticeably lower, or per-request times in the output feel too slow
   to use in practice, fall back to `qwen3.5:4b` (already referenced
   in `app/agent.py`'s `MODEL` constant if you need to swap it) or
   flag it so Cam can decide whether to use a hosted model instead.

6. **Make the app itself always-on** (Ollama already is, from step 4):
   ```bash
   bash deploy/install_launchd.sh
   ```
   This installs `~/Library/LaunchAgents/com.homecrm.server.plist`,
   starts the server, and sets it to restart automatically if it ever
   crashes and to start again on login/reboot. Verify with:
   ```bash
   launchctl list | grep homecrm
   curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/
   ```
   Expect a PID in the first command and `200` from the second.

   Note: the eval runs against a throwaway database, so it's safe to
   run any time without touching the family's real data.

6b. **Nightly backups** of `data/home.db` (3:00am, last 14 days kept in
   `backups/`):
   ```bash
   bash deploy/install_backup.sh
   launchctl start com.homecrm.backup && cat logs/backup.log
   ```
   Restore steps are at the top of `deploy/backup.py`.

7. **Get the LAN IP for home Wi-Fi access**:
   ```bash
   ipconfig getifaddr en0
   ```
   Use `http://<that IP>:8000/` from a phone on the same Wi-Fi.

8. **Tailscale for access away from home** (optional, do this if you
   want grocery-store-style access from the mini instead of the
   laptop):
   ```bash
   brew install --cask tailscale
   open -a Tailscale
   ```
   Then sign into the Tailscale app with the same account used on the
   laptop and phone. Get its stable Tailscale IP with:
   ```bash
   /Applications/Tailscale.app/Contents/MacOS/Tailscale ip -4
   ```
   That IP replaces the laptop's old Tailscale IP
   (`100.117.165.73`) for remote access going forward.

## Done when

- `launchctl list | grep homecrm` shows a running PID
- `http://localhost:8000/` and the LAN IP both return the app
- `tests/eval_requests.py` passes close to 20/20
- A phone on home Wi-Fi can load the calendar and chat with the agent
- (optional) Tailscale is connected and the new mini IP works from
  cell data

At that point the laptop's own launchd service (already removed) and
Tailscale connection can stay inactive — the Mac mini is now the
always-on host, matching Stage 4 of the original plan
(`Self-hosted family assistant plan.md`).

"""Two-way sync between Home CRM's calendar and a Google Calendar.

How it connects: a Google *service account* (a robot account) that the
family calendar is shared with ("Make changes to events"). Its key lives in
google-service-account.json (gitignored). No sign-in flow, nothing expires.
Free: the Calendar API costs nothing at household scale.

How it syncs (every POLL_SECONDS, and right after any local change):
  1. Deletions made here are sent to Google (gcal_tombstones).
  2. Every Google event from LOOKBACK_DAYS ago onward is read and compared
     with its local copy:
       - changed only in Google -> update the local copy
       - changed only here      -> send the local version to Google
       - changed in both        -> the most recent edit wins
       - deleted in Google      -> deleted here (unless edited here since)
  3. Local events not yet in Google are created there.

"Changed here" is detected with a fingerprint (synced_hash) of the synced
fields as of the last sync; "changed in Google" with Google's `updated` stamp.

Repeating events: simple repeats (every day/week/month/year, optional end)
sync as one repeating event both ways. A single occurrence that was moved or
cancelled in Google becomes a skipped date on the series plus, if moved, its
own event. Repeat patterns Home CRM can't represent (e.g. every Mon & Wed)
come in as individual events for the next year.

Who an event is for travels as a "(Name)" suffix on the Google title.
"""
import hashlib
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from . import tools
from .db import get_conn

KEY_FILE = Path(__file__).resolve().parent.parent / "google-service-account.json"
CALENDAR_ID = os.environ.get("HOME_CRM_GCAL_ID", "camandlorna@gmail.com")
API = "https://www.googleapis.com/calendar/v3"
SCOPES = ["https://www.googleapis.com/auth/calendar"]
POLL_SECONDS = 120
LOOKBACK_DAYS = 30
COMPLEX_EXPAND_DAYS = 365
DEFAULT_CREATOR_ID = 1  # created_by for events that came from Google (shown as "from Google")

SYNCED_FIELDS = ("title", "starts_at", "ends_at", "all_day", "location", "notes",
                 "assigned_to", "recurrence", "recur_until")
FREQ_TO_LOCAL = {"DAILY": "daily", "WEEKLY": "weekly", "MONTHLY": "monthly", "YEARLY": "yearly"}
FREQ_TO_GOOGLE = {v: k for k, v in FREQ_TO_LOCAL.items()}
WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def enabled():
    return KEY_FILE.exists() and os.environ.get("HOME_CRM_GCAL", "1") != "0"


def _log(msg):
    print(f"[gcal] {msg}", flush=True)


# ---------------------------------------------------------------- Google API

class GoogleError(Exception):
    pass


class Client:
    def __init__(self, calendar_id=None):
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        self._request = Request
        self.creds = service_account.Credentials.from_service_account_file(str(KEY_FILE), scopes=SCOPES)
        self.calendar_id = calendar_id or CALENDAR_ID
        self.http = httpx.Client(timeout=30)

    def _headers(self):
        if not self.creds.valid:
            self.creds.refresh(self._request())
        return {"Authorization": f"Bearer {self.creds.token}"}

    def call(self, method, path, ok=(200, 204), **kw):
        url = f"{API}{path}"
        for attempt in range(3):
            resp = self.http.request(method, url, headers=self._headers(), **kw)
            if resp.status_code in (429, 500, 502, 503) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            if resp.status_code not in ok:
                raise GoogleError(f"{method} {path} -> {resp.status_code}: {resp.text[:300]}")
            return resp.json() if resp.content else {}

    def _cal(self):
        return f"/calendars/{_q(self.calendar_id)}"

    def timezone(self):
        return self.call("GET", self._cal())["timeZone"]

    def list_events(self, time_min):
        items, token = [], None
        while True:
            params = {"singleEvents": "false", "showDeleted": "true", "maxResults": 2500,
                      "timeMin": time_min}
            if token:
                params["pageToken"] = token
            data = self.call("GET", f"{self._cal()}/events", params=params)
            items += data.get("items", [])
            token = data.get("nextPageToken")
            if not token:
                return items

    def instances(self, event_id, time_min, time_max):
        items, token = [], None
        while True:
            params = {"timeMin": time_min, "timeMax": time_max, "showDeleted": "true", "maxResults": 2500}
            if token:
                params["pageToken"] = token
            data = self.call("GET", f"{self._cal()}/events/{_q(event_id)}/instances", params=params)
            items += data.get("items", [])
            token = data.get("nextPageToken")
            if not token:
                return items

    def insert(self, body):
        return self.call("POST", f"{self._cal()}/events", json=body)

    def patch(self, event_id, body):
        return self.call("PATCH", f"{self._cal()}/events/{_q(event_id)}", json=body)

    def delete(self, event_id):
        # 404/410: already gone, which is what we wanted
        self.call("DELETE", f"{self._cal()}/events/{_q(event_id)}", ok=(200, 204, 404, 410))


def _q(s):
    from urllib.parse import quote
    return quote(s, safe="")


# ---------------------------------------------------------------- field mapping

def fingerprint(row):
    return hashlib.sha1(json.dumps([row.get(f) for f in SYNCED_FIELDS], default=str).encode()).hexdigest()


def _people():
    return {p["id"]: p["name"] for p in tools.list_people()}


def _parse_utc(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _local_naive(dt_str, tz):
    """Google dateTime (with offset) -> naive local 'YYYY-MM-DDTHH:MM' in tz."""
    return datetime.fromisoformat(dt_str).astimezone(tz).replace(tzinfo=None).isoformat(timespec="minutes")


def _parse_rrule(lines, start_local, tz):
    """Returns (recurrence, recur_until, exdates, simple). simple=False means
    Home CRM can't represent the pattern and it should be expanded instead."""
    rrule, exdates = None, []
    for line in lines or []:
        if line.startswith("RRULE:"):
            if rrule:
                return None, None, [], False  # more than one rule
            rrule = dict(part.split("=", 1) for part in line[6:].split(";") if "=" in part)
        elif line.startswith("EXDATE"):
            for value in line.split(":", 1)[1].split(","):
                value = value.strip()
                if "T" in value:
                    dt = (_parse_utc(value[:8] + "T" + value[9:15].ljust(6, "0") + "Z")
                          if value.endswith("Z") else datetime.strptime(value[:15], "%Y%m%dT%H%M%S"))
                    exdates.append((dt.astimezone(tz) if dt.tzinfo else dt).date().isoformat())
                else:
                    exdates.append(datetime.strptime(value[:8], "%Y%m%d").date().isoformat())
        elif line.startswith("RDATE"):
            return None, None, [], False
    if not rrule:
        return None, None, exdates, True
    freq = FREQ_TO_LOCAL.get(rrule.get("FREQ"))
    allowed = {"FREQ", "UNTIL", "COUNT", "INTERVAL", "WKST", "BYDAY", "BYMONTHDAY", "BYMONTH"}
    if not freq or set(rrule) - allowed or rrule.get("INTERVAL", "1") != "1":
        return None, None, [], False
    start = datetime.fromisoformat(start_local)
    # BY* parts are only OK when they just restate the start date
    if "BYDAY" in rrule and not (freq == "weekly" and rrule["BYDAY"] == WEEKDAYS[start.weekday()]):
        return None, None, [], False
    if "BYMONTHDAY" in rrule and rrule["BYMONTHDAY"] not in (str(start.day), "-1" if start.day == 31 else "x"):
        return None, None, [], False
    if "BYMONTH" in rrule and not (freq == "yearly" and rrule["BYMONTH"] == str(start.month)):
        return None, None, [], False
    until = None
    if "UNTIL" in rrule:
        u = rrule["UNTIL"]
        if u.endswith("Z"):
            until = _parse_utc(u[:8] + "T" + u[9:15] + "Z").astimezone(tz).date()
        else:
            until = datetime.strptime(u[:8], "%Y%m%d").date()
    elif "COUNT" in rrule:
        until = tools._nth(start, freq, int(rrule["COUNT"]) - 1).date()
    return freq, until.isoformat() if until else None, exdates, True


def from_google(g, tz, people_by_name):
    """Google event -> (local fields, exdates, simple)."""
    title = (g.get("summary") or "(no title)").strip()
    private = (g.get("extendedProperties") or {}).get("private") or {}
    assigned = None
    m = re.search(r"\s\(([^()]+)\)$", title)
    if m and m.group(1).lower() in people_by_name:
        assigned = people_by_name[m.group(1).lower()]
        title = title[: m.start()].rstrip()
    elif private.get("homecrm_for", "").lower() in people_by_name:
        assigned = people_by_name[private["homecrm_for"].lower()]

    start, end = g["start"], g.get("end") or g["start"]
    if "date" in start:
        all_day = 1
        s = date.fromisoformat(start["date"])
        last = date.fromisoformat(end.get("date", start["date"])) - timedelta(days=1)  # Google's end is exclusive
        starts_at = s.isoformat() + "T00:00"
        ends_at = last.isoformat() + "T00:00" if last > s else None
    else:
        all_day = 0
        starts_at = _local_naive(start["dateTime"], tz)
        ends_at = _local_naive(end["dateTime"], tz) if end.get("dateTime") else None

    recurrence, recur_until, exdates, simple = _parse_rrule(g.get("recurrence"), starts_at, tz)
    fields = {
        "title": title,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "all_day": all_day,
        "location": g.get("location") or None,
        "notes": g.get("description") or None,
        "assigned_to": assigned,
        "recurrence": recurrence,
        "recur_until": recur_until,
    }
    return fields, exdates, simple


def to_google(row, tz_name, people, include_recurrence=True):
    """Local event row -> Google event body (for insert or patch)."""
    name = people.get(row.get("assigned_to"))
    body = {
        "summary": row["title"] + (f" ({name})" if name else ""),
        "location": row.get("location") or "",
        "description": row.get("notes") or "",
        "status": "confirmed",  # also revives an event deleted in Google
        "extendedProperties": {"private": {"homecrm_id": str(row["id"]), "homecrm_for": name or ""}},
    }
    start = datetime.fromisoformat(row["starts_at"])
    end = datetime.fromisoformat(row["ends_at"]) if row.get("ends_at") else None
    if row.get("all_day"):
        last = end.date() if end and end.date() > start.date() else start.date()
        body["start"] = {"date": start.date().isoformat()}
        body["end"] = {"date": (last + timedelta(days=1)).isoformat()}
    else:
        if not end or end <= start:
            end = start + timedelta(hours=1)
        body["start"] = {"dateTime": start.isoformat(timespec="seconds"), "timeZone": tz_name}
        body["end"] = {"dateTime": end.isoformat(timespec="seconds"), "timeZone": tz_name}
    if include_recurrence:
        if row.get("recurrence") in FREQ_TO_GOOGLE:
            rule = f"RRULE:FREQ={FREQ_TO_GOOGLE[row['recurrence']]}"
            if row["recurrence"] == "monthly" and start.day == 31:
                rule += ";BYMONTHDAY=-1"
            if row.get("recur_until"):
                until = date.fromisoformat(row["recur_until"][:10])
                if row.get("all_day"):
                    rule += f";UNTIL={until.strftime('%Y%m%d')}"
                else:
                    end_of_day = datetime.combine(until, datetime.max.time().replace(microsecond=0),
                                                  tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)
                    rule += f";UNTIL={end_of_day.strftime('%Y%m%dT%H%M%SZ')}"
            body["recurrence"] = [rule]
        else:
            body["recurrence"] = []
    return body


# ---------------------------------------------------------------- the sync

_lock = threading.Lock()
_status = {"last_sync": None, "last_error": None, "summary": None}


def status():
    return dict(_status, enabled=enabled(), calendar=CALENDAR_ID)


def _rows():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM events")]


def _write_from_google(conn, event_id, fields, g, exdates=None):
    """Applies Google's version to a local row and marks it in sync."""
    cols = dict(fields)
    cols.update(google_updated=g.get("updated"), synced_hash=fingerprint(fields),
                updated_at=g.get("updated"))
    if exdates is not None:
        cols["exdates"] = json.dumps(sorted(set(exdates))) if exdates else None
    sets = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(f"UPDATE events SET {sets} WHERE id = ?", (*cols.values(), event_id))


def _insert_from_google(conn, fields, g, exdates=None):
    cols = dict(fields)
    cols.update(created_by=DEFAULT_CREATOR_ID, source="google", google_id=g["id"],
                google_updated=g.get("updated"), synced_hash=fingerprint(fields), updated_at=g.get("updated"),
                exdates=json.dumps(sorted(set(exdates))) if exdates else None)
    conn.execute(f"INSERT INTO events ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                 list(cols.values()))


def _mark_pushed(conn, row, g):
    conn.execute("UPDATE events SET google_id = ?, google_updated = ?, synced_hash = ? WHERE id = ?",
                 (g["id"], g.get("updated"), fingerprint(row), row["id"]))


def _locally_changed(row):
    return row.get("synced_hash") is None or fingerprint(row) != row["synced_hash"]


def _newer(a, b):
    """True if UTC ISO timestamp a is later than b (missing counts as oldest)."""
    if not a:
        return False
    if not b:
        return True
    return _parse_utc(a) > _parse_utc(b)


def sync_once(client=None):
    """One full sync pass. Returns a dict of counts."""
    with _lock:
        client = client or Client()
        tz_name = client.timezone()
        tz = ZoneInfo(tz_name)
        people = _people()
        people_by_name = {name.lower(): pid for pid, name in people.items()}
        counts = dict(pushed_deletes=0, pulled_new=0, pulled_updates=0, pulled_deletes=0,
                      pushed_updates=0, pushed_new=0)

        # 1. deletions made here -> Google
        with get_conn() as conn:
            tombstones = [r["google_id"] for r in conn.execute("SELECT google_id FROM gcal_tombstones")]
        for gid in tombstones:
            client.delete(gid)
            with get_conn() as conn:
                conn.execute("DELETE FROM gcal_tombstones WHERE google_id = ?", (gid,))
                conn.commit()
            counts["pushed_deletes"] += 1

        # 2. Google -> here
        now = datetime.now(timezone.utc)
        time_min = (now - timedelta(days=LOOKBACK_DAYS)).isoformat(timespec="seconds").replace("+00:00", "Z")
        items = client.list_events(time_min)
        masters = [g for g in items if not g.get("recurringEventId")]
        overrides = [g for g in items if g.get("recurringEventId")]

        # repeating patterns we can't represent: expand into individual occurrences
        singles = []
        series_exdates = {}  # google series id -> extra skipped dates
        expanded_series = set()
        for g in masters:
            if g.get("status") != "cancelled" and g.get("recurrence"):
                _, _, _, simple = _parse_rrule(g["recurrence"], from_google(g, tz, people_by_name)[0]["starts_at"], tz)
                if not simple:
                    expanded_series.add(g["id"])
                    t_max = (now + timedelta(days=COMPLEX_EXPAND_DAYS)).isoformat(timespec="seconds").replace("+00:00", "Z")
                    singles += [i for i in client.instances(g["id"], time_min, t_max)]
                    continue
            singles.append(g)
        for g in overrides:
            if g["recurringEventId"] in expanded_series:
                continue  # already covered by the expansion
            orig = g.get("originalStartTime") or {}
            day = orig.get("date") or (_local_naive(orig["dateTime"], tz)[:10] if orig.get("dateTime") else None)
            if day:
                series_exdates.setdefault(g["recurringEventId"], []).append(day)
            if g.get("status") != "cancelled":
                singles.append({**g, "recurrence": None})  # a moved occurrence: its own event
            else:
                singles.append(g)  # cancelled occurrence: delete any local copy of it

        local_by_gid = {r["google_id"]: r for r in _rows() if r.get("google_id")}
        seen = set()
        with get_conn() as conn:
            for g in singles:
                gid = g["id"]
                seen.add(gid)
                local = local_by_gid.get(gid)
                if g.get("status") == "cancelled":
                    if local and not _locally_changed(local):
                        conn.execute("DELETE FROM events WHERE id = ?", (local["id"],))
                        counts["pulled_deletes"] += 1
                    continue  # edited here since -> pushed back below, which revives it
                fields, exdates, _ = from_google(g, tz, people_by_name)
                exdates = exdates + series_exdates.get(gid, [])
                if local is None:
                    homecrm_id = ((g.get("extendedProperties") or {}).get("private") or {}).get("homecrm_id")
                    orphan = conn.execute("SELECT id FROM events WHERE id = ? AND google_id IS NULL",
                                          (homecrm_id,)).fetchone() if homecrm_id else None
                    if orphan:  # created here, sent to Google, but the link wasn't saved
                        conn.execute("UPDATE events SET google_id = ? WHERE id = ?", (gid, orphan["id"]))
                        _write_from_google(conn, orphan["id"], fields, g, exdates)
                    else:
                        _insert_from_google(conn, fields, g, exdates)
                    counts["pulled_new"] += 1
                    continue
                google_changed = g.get("updated") != local.get("google_updated")
                here_changed = _locally_changed(local)
                if google_changed and (not here_changed or _newer(g.get("updated"), local.get("updated_at"))):
                    _write_from_google(conn, local["id"], fields, g, exdates)
                    counts["pulled_updates"] += 1
                elif not here_changed:
                    # nothing to sync, but keep skipped dates current
                    conn.execute("UPDATE events SET exdates = ? WHERE id = ?",
                                 (json.dumps(sorted(set(exdates))) if exdates else None, local["id"]))
            conn.commit()

        # 3. here -> Google: local edits, revivals, and brand-new events
        google_by_id = {g["id"]: g for g in singles}
        window_start = (now - timedelta(days=LOOKBACK_DAYS)).date()
        for row in _rows():
            if row.get("google_id"):
                if not _locally_changed(row):
                    continue
                g = google_by_id.get(row["google_id"])
                if g and g.get("status") != "cancelled" and g.get("updated") != row.get("google_updated") \
                        and not _newer(row.get("updated_at"), g.get("updated")):
                    continue  # Google's newer version was applied above
                had_recurrence = bool(g and g.get("recurrence"))
                is_instance = bool(g and g.get("recurringEventId"))
                body = to_google(row, tz_name, people,
                                 include_recurrence=not is_instance and (bool(row.get("recurrence")) or had_recurrence))
                try:
                    result = client.patch(row["google_id"], body)
                except GoogleError as e:
                    if " 404" in str(e) or " 410" in str(e):
                        result = client.insert(to_google(row, tz_name, people))  # gone for good: recreate
                    else:
                        raise
                with get_conn() as conn:
                    _mark_pushed(conn, row, result)
                    conn.commit()
                counts["pushed_updates"] += 1
            else:
                last = row.get("ends_at") or row["starts_at"]
                active = datetime.fromisoformat(last).date() >= window_start or (
                    row.get("recurrence") and (not row.get("recur_until") or
                                               date.fromisoformat(row["recur_until"][:10]) >= window_start))
                if not active:
                    continue
                result = client.insert(to_google(row, tz_name, people))
                with get_conn() as conn:
                    _mark_pushed(conn, row, result)
                    conn.commit()
                counts["pushed_new"] += 1
        return counts


# ---------------------------------------------------------------- background loop

_wake = threading.Event()
_started = False


def request_sync():
    """Ask the background loop to sync soon (called after local changes)."""
    _wake.set()


def _loop():
    time.sleep(3)
    while True:
        _wake.clear()
        try:
            counts = sync_once()
            _status.update(last_sync=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           last_error=None, summary=counts)
            changed = {k: v for k, v in counts.items() if v}
            if changed:
                _log(f"synced: {changed}")
        except Exception as e:
            _status.update(last_error=f"{type(e).__name__}: {e}"[:300])
            _log(f"sync failed: {type(e).__name__}: {e}")
        # wait for the next poll, or wake early after a local change (debounced)
        if _wake.wait(POLL_SECONDS):
            time.sleep(2)


def start_background():
    global _started
    if _started or not enabled():
        return
    _started = True
    tools.on_events_changed.append(request_sync)
    threading.Thread(target=_loop, name="gcal-sync", daemon=True).start()
    _log(f"two-way sync with {CALENDAR_ID} started (every {POLL_SECONDS}s + on change)")

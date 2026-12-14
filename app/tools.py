"""The only code allowed to touch the database.

The AI agent calls these same functions as its tools, so the model
never runs raw SQL against the family's data.
"""
import calendar as calendar_mod
import json
from datetime import date, datetime, timedelta, timezone

from .db import get_conn

RECURRENCES = ("daily", "weekly", "monthly", "yearly")

# Called (with no arguments) after any calendar change, so the Google sync can
# push it promptly. gcal.py registers itself here; kept as a hook so this
# module doesn't depend on the sync.
on_events_changed = []


def _events_changed():
    for callback in on_events_changed:
        try:
            callback()
        except Exception:
            pass


def _now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- people

def list_people():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM people ORDER BY id")]


# ---------------------------------------------------------------- events

EVENT_FIELDS = (
    "title", "starts_at", "ends_at", "location", "notes", "assigned_to",
    "all_day", "recurrence", "recur_until", "starred",
)


def add_event(title, starts_at, created_by, ends_at=None, location=None, notes=None,
              assigned_to=None, all_day=False, recurrence=None, recur_until=None, starred=False):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO events (title, starts_at, ends_at, location, notes, created_by, "
            "assigned_to, all_day, recurrence, recur_until, starred, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title, starts_at, ends_at, location, notes, created_by, assigned_to,
             1 if all_day else 0, recurrence, recur_until, 1 if starred else 0, _now_utc()),
        )
        conn.commit()
    _events_changed()
    return cur.lastrowid


def get_event(event_id):
    """The raw event row (no joined names), or None."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return dict(row) if row else None


def set_starred(event_id, starred):
    """Stars/unstars an event. Local only (Google has no equivalent), so it
    doesn't count as an edit for sync purposes."""
    with get_conn() as conn:
        cur = conn.execute("UPDATE events SET starred = ? WHERE id = ?", (1 if starred else 0, event_id))
        conn.commit()
    return cur.rowcount > 0


def update_event(event_id, **changes):
    """Updates only the fields passed in. Returns True if the event exists."""
    fields = {k: v for k, v in changes.items() if k in EVENT_FIELDS}
    with get_conn() as conn:
        if not fields:
            return conn.execute("SELECT 1 FROM events WHERE id = ?", (event_id,)).fetchone() is not None
        fields["updated_at"] = _now_utc()
        sets = ", ".join(f"{k} = ?" for k in fields)
        cur = conn.execute(f"UPDATE events SET {sets} WHERE id = ?", (*fields.values(), event_id))
        conn.commit()
    _events_changed()
    return cur.rowcount > 0


def delete_event(event_id):
    """Deletes the event (every repeat, if it repeats). Returns True if it existed."""
    with get_conn() as conn:
        row = conn.execute("SELECT google_id FROM events WHERE id = ?", (event_id,)).fetchone()
        if row and row["google_id"]:
            conn.execute("INSERT OR IGNORE INTO gcal_tombstones (google_id) VALUES (?)", (row["google_id"],))
        cur = conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        conn.commit()
    _events_changed()
    return cur.rowcount > 0


_EVENT_SELECT = (
    "SELECT events.*, p1.name AS created_by_name, p2.name AS assigned_to_name, "
    "p1.color AS created_by_color, p2.color AS assigned_to_color "
    "FROM events "
    "JOIN people p1 ON p1.id = events.created_by "
    "LEFT JOIN people p2 ON p2.id = events.assigned_to "
)


def get_event_full(event_id):
    with get_conn() as conn:
        row = conn.execute(_EVENT_SELECT + "WHERE events.id = ?", (event_id,)).fetchone()
        return dict(row) if row else None


def _all_events():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(_EVENT_SELECT + "ORDER BY starts_at")]


def _add_months(dt, n):
    m = dt.month - 1 + n
    year, month = dt.year + m // 12, m % 12 + 1
    return dt.replace(year=year, month=month, day=min(dt.day, calendar_mod.monthrange(year, month)[1]))


def _nth(base, recurrence, n):
    if recurrence == "daily":
        return base + timedelta(days=n)
    if recurrence == "weekly":
        return base + timedelta(weeks=n)
    if recurrence == "monthly":
        return _add_months(base, n)
    if recurrence == "yearly":
        return _add_months(base, 12 * n)
    return base


def occurrences(event, start, end):
    """Yields a copy of `event` for each time it happens overlapping the
    dates start..end (inclusive), with starts_at/ends_at moved to that time."""
    base = datetime.fromisoformat(event["starts_at"])
    length = timedelta(0)
    if event.get("ends_at"):
        length = max(datetime.fromisoformat(event["ends_at"]) - base, timedelta(0))
    recurrence = event.get("recurrence") if event.get("recurrence") in RECURRENCES else None
    until = date.fromisoformat(event["recur_until"][:10]) if event.get("recur_until") else None
    skip = set(json.loads(event["exdates"])) if event.get("exdates") else set()

    n = 0
    # jump close to `start` instead of stepping through years of daily repeats
    step_days = {"daily": 1, "weekly": 7}.get(recurrence)
    if step_days:
        gap = (start - base.date()).days - length.days
        n = max(0, gap // step_days - 1)

    while n < 10000:
        s = _nth(base, recurrence, n)
        if s.date() > end or (until and s.date() > until):
            break
        e = s + length
        if e.date() >= start and s.date().isoformat() not in skip:
            occ = dict(event)
            occ["starts_at"] = s.isoformat(timespec="minutes")
            occ["ends_at"] = e.isoformat(timespec="minutes") if event.get("ends_at") else None
            yield occ
        if not recurrence:
            break
        n += 1


def events_between(start, end):
    """Every occurrence (repeats expanded) overlapping start..end, sorted."""
    out = []
    for ev in _all_events():
        out.extend(occurrences(ev, start, end))
    out.sort(key=lambda e: e["starts_at"])
    return out


def list_events(upcoming_only=True, starred_only=False):
    """One entry per event. When upcoming_only, past events are dropped and
    repeating events show their next occurrence."""
    events = _all_events()
    if starred_only:
        events = [e for e in events if e.get("starred")]
    if not upcoming_only:
        return events
    today = date.today()
    horizon = today + timedelta(days=3660)
    out = []
    for ev in events:
        nxt = next(occurrences(ev, today, horizon), None)
        if nxt:
            out.append(nxt)
    out.sort(key=lambda e: e["starts_at"])
    return out


# ---------------------------------------------------------------- lists

def list_lists():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM lists ORDER BY id")]


def create_list(name):
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO lists (name) VALUES (?)", (name,))
        conn.commit()
        return cur.lastrowid


# ---------------------------------------------------------------- items

ITEM_FIELDS = ("list_id", "text", "done", "assigned_to")


def add_item(list_id, text, created_by, assigned_to=None):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO items (list_id, text, created_by, assigned_to) VALUES (?, ?, ?, ?)",
            (list_id, text, created_by, assigned_to),
        )
        conn.commit()
        return cur.lastrowid


def get_item(item_id):
    """The raw item row (no joined names), or None."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None


def list_items(list_id=None, include_done=False):
    with get_conn() as conn:
        q = "SELECT items.*, p1.name AS created_by_name, p2.name AS assigned_to_name " \
            "FROM items " \
            "JOIN people p1 ON p1.id = items.created_by " \
            "LEFT JOIN people p2 ON p2.id = items.assigned_to "
        conds, params = [], []
        if list_id is not None:
            conds.append("items.list_id = ?")
            params.append(list_id)
        if not include_done:
            conds.append("items.done = 0")
        if conds:
            q += "WHERE " + " AND ".join(conds) + " "
        q += "ORDER BY items.id"
        return [dict(r) for r in conn.execute(q, params)]


def complete_item(item_id, done=True):
    update_item(item_id, done=1 if done else 0)


def update_item(item_id, **changes):
    fields = {k: v for k, v in changes.items() if k in ITEM_FIELDS}
    if not fields:
        return
    with get_conn() as conn:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE items SET {sets} WHERE id = ?", (*fields.values(), item_id))
        conn.commit()


def delete_item(item_id):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
        return cur.rowcount > 0


def clear_done(list_id):
    """Deletes every checked-off item on a list; returns the removed rows."""
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM items WHERE list_id = ? AND done = 1", (list_id,))]
        conn.execute("DELETE FROM items WHERE list_id = ? AND done = 1", (list_id,))
        conn.commit()
        return rows


# ---------------------------------------------------------------- chat history

def get_chat(profile):
    with get_conn() as conn:
        row = conn.execute("SELECT history FROM chats WHERE profile = ?", (profile,)).fetchone()
        return json.loads(row["history"]) if row else []


def save_chat(profile, history):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO chats (profile, history, updated_at) VALUES (?, ?, datetime('now')) "
            "ON CONFLICT(profile) DO UPDATE SET history = excluded.history, updated_at = excluded.updated_at",
            (profile, json.dumps(history, default=str)),
        )
        conn.commit()


def clear_chat(profile):
    with get_conn() as conn:
        conn.execute("DELETE FROM chats WHERE profile = ?", (profile,))
        conn.commit()


# ---------------------------------------------------------------- undo journal

_UNDO_TABLES = ("events", "items", "lists")


def log_action(profile, summary, created=(), before=(), turn=None):
    """Records an agent change. created: [(table, id)] rows it added.
    before: [(table, row_dict)] rows as they were before it changed/deleted them."""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO agent_actions (profile, summary, created, before, turn) VALUES (?, ?, ?, ?, ?)",
            (profile, summary, json.dumps(list(created)), json.dumps(list(before), default=str), turn),
        )
        conn.commit()


def undo_last(profile, exclude_turn=None):
    """Reverts this profile's most recent agent reply that changed something
    -- every change in that reply, newest first. Returns a summary, or None
    if there's nothing to undo. exclude_turn skips the reply in progress."""
    with get_conn() as conn:
        latest = conn.execute(
            "SELECT * FROM agent_actions WHERE profile = ? AND undone = 0 AND (? IS NULL OR turn IS NOT ?) "
            "ORDER BY id DESC LIMIT 1",
            (profile, exclude_turn, exclude_turn),
        ).fetchone()
        if latest is None:
            return None
        if latest["turn"]:
            actions = conn.execute(
                "SELECT * FROM agent_actions WHERE profile = ? AND undone = 0 AND turn = ? ORDER BY id DESC",
                (profile, latest["turn"]),
            ).fetchall()
        else:
            actions = [latest]
        for action in actions:
            _undo_one(conn, action)
        conn.commit()
    _events_changed()
    return "; ".join(a["summary"] for a in reversed(actions))


def _undo_one(conn, action):
    for table, row_id in reversed(json.loads(action["created"])):
        if table not in _UNDO_TABLES:
            continue
        if table == "lists":
            conn.execute("DELETE FROM items WHERE list_id = ?", (row_id,))
        if table == "events":
            synced = conn.execute("SELECT google_id FROM events WHERE id = ?", (row_id,)).fetchone()
            if synced and synced["google_id"]:
                conn.execute("INSERT OR IGNORE INTO gcal_tombstones (google_id) VALUES (?)", (synced["google_id"],))
        conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
    for table, row in json.loads(action["before"]):
        if table not in _UNDO_TABLES:
            continue
        if table == "events":
            # the restored version is a new local change: push it to Google
            # (reviving the Google event if it was deleted there)
            row = {**row, "synced_hash": None, "updated_at": _now_utc()}
            if row.get("google_id"):
                conn.execute("DELETE FROM gcal_tombstones WHERE google_id = ?", (row["google_id"],))
        cols = list(row.keys())
        conn.execute(
            f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [row[c] for c in cols],
        )
    conn.execute("UPDATE agent_actions SET undone = 1 WHERE id = ?", (action["id"],))

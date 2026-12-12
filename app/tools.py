"""The only code allowed to touch the database.

The AI agent (added later) will call these same functions as its
tools, so the model never runs raw SQL against the family's data.
"""
from .db import get_conn


def list_people():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM people ORDER BY id")]


def add_event(title, starts_at, created_by, ends_at=None, location=None, notes=None, assigned_to=None):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO events (title, starts_at, ends_at, location, notes, created_by, assigned_to) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title, starts_at, ends_at, location, notes, created_by, assigned_to),
        )
        conn.commit()
        return cur.lastrowid


def list_events(upcoming_only=True):
    with get_conn() as conn:
        q = "SELECT events.*, p1.name AS created_by_name, p2.name AS assigned_to_name, " \
            "p1.color AS created_by_color, p2.color AS assigned_to_color " \
            "FROM events " \
            "JOIN people p1 ON p1.id = events.created_by " \
            "LEFT JOIN people p2 ON p2.id = events.assigned_to "
        if upcoming_only:
            q += "WHERE date(starts_at) >= date('now') "
        q += "ORDER BY starts_at"
        return [dict(r) for r in conn.execute(q)]


def delete_event(event_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
        conn.commit()


def list_lists():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM lists ORDER BY id")]


def add_item(list_id, text, created_by, assigned_to=None):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO items (list_id, text, created_by, assigned_to) VALUES (?, ?, ?, ?)",
            (list_id, text, created_by, assigned_to),
        )
        conn.commit()
        return cur.lastrowid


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
    with get_conn() as conn:
        conn.execute("UPDATE items SET done = ? WHERE id = ?", (1 if done else 0, item_id))
        conn.commit()


def delete_item(item_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()

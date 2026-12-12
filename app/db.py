import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "home.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#888888'
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT,
    location TEXT,
    notes TEXT,
    created_by INTEGER NOT NULL REFERENCES people(id),
    assigned_to INTEGER REFERENCES people(id)
);

CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    owner INTEGER REFERENCES people(id)
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    list_id INTEGER NOT NULL REFERENCES lists(id),
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER NOT NULL REFERENCES people(id),
    assigned_to INTEGER REFERENCES people(id)
);
"""

SEED = """
INSERT OR IGNORE INTO people (id, name, color) VALUES (1, 'Cam', '#3b82f6');
INSERT OR IGNORE INTO people (id, name, color) VALUES (2, 'Lorna', '#22c55e');
INSERT OR IGNORE INTO lists (id, name, owner) VALUES (1, 'Groceries', NULL);
INSERT OR IGNORE INTO lists (id, name, owner) VALUES (2, 'To-do', NULL);
"""


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        conn.executescript(SEED)
        conn.commit()


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()

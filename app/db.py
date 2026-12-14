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
    assigned_to INTEGER REFERENCES people(id),
    all_day INTEGER NOT NULL DEFAULT 0,
    recurrence TEXT,   -- NULL, 'daily', 'weekly', 'monthly' or 'yearly'
    recur_until TEXT,  -- last date a repeating event happens (YYYY-MM-DD), or NULL
    exdates TEXT,      -- JSON list of YYYY-MM-DD dates a repeating event skips (from Google)
    source TEXT NOT NULL DEFAULT 'local',  -- 'local' or 'google' (where it was created)
    updated_at TEXT,   -- UTC ISO time of the last local change, for sync conflicts
    google_id TEXT UNIQUE,  -- the matching Google Calendar event id, once synced
    google_updated TEXT,    -- Google's 'updated' stamp as of the last sync
    synced_hash TEXT        -- fingerprint of the synced fields as of the last sync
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

-- one saved conversation per agent profile, as the raw model message list (JSON)
CREATE TABLE IF NOT EXISTS chats (
    profile TEXT PRIMARY KEY,
    history TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT
);

-- Google events deleted here, waiting to be deleted in Google on the next sync
CREATE TABLE IF NOT EXISTS gcal_tombstones (
    google_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- what the agent changed, so "undo that" can put it back
CREATE TABLE IF NOT EXISTS agent_actions (
    id INTEGER PRIMARY KEY,
    profile TEXT NOT NULL,
    summary TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT '[]',  -- JSON [[table, id], ...] rows the action added
    before TEXT NOT NULL DEFAULT '[]',   -- JSON [[table, row], ...] rows as they were before
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    undone INTEGER NOT NULL DEFAULT 0,
    turn TEXT          -- actions from one agent reply share a turn, and undo together
);
"""

# Columns added after the first release; init_db adds them to older databases.
MIGRATIONS = {
    "events": {
        "all_day": "INTEGER NOT NULL DEFAULT 0",
        "recurrence": "TEXT",
        "recur_until": "TEXT",
        "exdates": "TEXT",
        "source": "TEXT NOT NULL DEFAULT 'local'",
        "updated_at": "TEXT",
        "google_id": "TEXT",
        "google_updated": "TEXT",
        "synced_hash": "TEXT",
        "starred": "INTEGER NOT NULL DEFAULT 0",  # local only; never sent to Google
    },
    "agent_actions": {
        "turn": "TEXT",
    },
}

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
        for table, columns in MIGRATIONS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, decl in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS events_google_id ON events(google_id)")
        conn.executescript(SEED)
        conn.commit()


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)  # the sync thread and web requests share the file
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()

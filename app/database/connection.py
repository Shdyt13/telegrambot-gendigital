"""SQLite database connection management and idempotent schema initialization."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER NOT NULL UNIQUE,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS auto_reply_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'umum',
    response_text TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS keywords (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER NOT NULL,
    keyword TEXT NOT NULL,
    FOREIGN KEY (rule_id) REFERENCES auto_reply_rules(id) ON DELETE CASCADE,
    UNIQUE (rule_id, keyword)
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    incoming_message TEXT NOT NULL,
    outgoing_message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'processed',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS admin_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT 'admin',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS user_sessions (
    user_id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL DEFAULT 'bot',
    current_step TEXT NOT NULL DEFAULT 'idle',
    draft_payload TEXT NOT NULL DEFAULT '{}',
    entry_source TEXT NOT NULL DEFAULT '',
    last_fallback_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS consultation_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_code TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    username TEXT,
    full_name TEXT,
    segment TEXT NOT NULL,
    service_type TEXT NOT NULL,
    brief TEXT NOT NULL,
    contact_info TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    admin_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS admin_message_bridge (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_chat_id INTEGER NOT NULL,
    admin_message_id INTEGER NOT NULL,
    customer_user_id INTEGER NOT NULL,
    ticket_code TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (admin_chat_id, admin_message_id)
);

CREATE INDEX IF NOT EXISTS idx_users_telegram_id ON users(telegram_id);
CREATE INDEX IF NOT EXISTS idx_keywords_rule_id ON keywords(rule_id);
CREATE INDEX IF NOT EXISTS idx_conversations_user_id ON conversations(user_id);
CREATE INDEX IF NOT EXISTS idx_conversations_created_at ON conversations(created_at);
CREATE INDEX IF NOT EXISTS idx_tickets_user_id ON consultation_tickets(user_id);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON consultation_tickets(status);
CREATE INDEX IF NOT EXISTS idx_bridge_lookup ON admin_message_bridge(admin_chat_id, admin_message_id);
"""


class DatabaseConnection:
    """Manages SQLite database connections and idempotent schema lifecycle."""

    def __init__(self, db_path: str | Path = "data/bot.db") -> None:
        self._db_path = Path(db_path)

    @property
    def db_path(self) -> Path:
        """Return the resolved path to the SQLite database file."""
        return self._db_path

    def initialize(self) -> None:
        """Ensure parent directory exists and create database tables if missing."""
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)

        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Context manager yielding a configured SQLite connection with auto-commit/rollback."""
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

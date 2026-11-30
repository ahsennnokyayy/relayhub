"""SQLite persistence layer (users and messages).

Owner: Group 1 (Nurevşan Çiftçi & Muhammed Talha Akın)
Contract: PROTOKOL.md sections 6.2 and 7.
Rule: every query uses ? parameters. Every method runs inside `with self._lock:`.
"""

import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username        TEXT PRIMARY KEY,
    salt            BLOB NOT NULL,
    password_hash   BLOB NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    lockout_until   REAL    NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id     TEXT NOT NULL UNIQUE,
    sender     TEXT NOT NULL,
    receiver   TEXT NOT NULL DEFAULT '',
    timestamp  TEXT NOT NULL,
    payload    TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_receiver ON messages(receiver);
CREATE INDEX IF NOT EXISTS idx_messages_sender   ON messages(sender);
"""


class Database:
    """Thread-safe wrapper around one SQLite connection."""

    def __init__(self, path="chat.db"):
        raise NotImplementedError("Group 1")

    def init_db(self):
        """Enable WAL mode and create tables if they do not exist."""
        raise NotImplementedError("Group 1")

    def register_user(self, username, salt, password_hash):
        """Insert a new user. Return False if the username already exists."""
        raise NotImplementedError("Group 1")

    def user_exists(self, username):
        """Return True if the username is registered."""
        raise NotImplementedError("Group 1")

    def get_user(self, username):
        """Return the user row as a dict, or None."""
        raise NotImplementedError("Group 1")

    def update_login_status(self, username, failed_attempts, lockout_until):
        """Store the failed-login counter and lockout time."""
        raise NotImplementedError("Group 1")

    def save_message(self, msg_id, sender, receiver, timestamp, payload, created_at):
        """Store a message. Return False if msg_id was already stored (duplicate)."""
        raise NotImplementedError("Group 1")

    def get_recent_history(self, username, limit=50):
        """Return the last `limit` messages visible to username, oldest first."""
        raise NotImplementedError("Group 1")

    def count_messages(self):
        """Return the number of stored messages (used by the stress test)."""
        raise NotImplementedError("Group 1")

    def close(self):
        """Close the connection."""
        raise NotImplementedError("Group 1")

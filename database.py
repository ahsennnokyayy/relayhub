"""SQLite persistence layer (users and messages).

Owner: Group 1 (Nurevşan Çiftçi & Muhammed Talha Akın)
Contract: PROTOKOL.md sections 6.2 and 7.
Rule: every query uses ? parameters. Every method runs inside `with self._lock:`.
"""

import sqlite3
import threading

from protocol import HISTORY_LIMIT, ROLES

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username        TEXT PRIMARY KEY,
    salt            BLOB NOT NULL,
    password_hash   BLOB NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    lockout_until   REAL    NOT NULL DEFAULT 0,
    role            TEXT    NOT NULL DEFAULT 'user'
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

# Old chat.db files (PROTOKOL.md v1.0) have no role column. init_db adds it with this command.
ADD_ROLE_COLUMN = "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'"


class Database:
    """Thread-safe wrapper around one SQLite connection."""

    def __init__(self, path="chat.db"):
        """Open one SQLite connection that all server threads share."""
        # check_same_thread=False: worker threads and the dispatcher use the same connection.
        self._conn = sqlite3.connect(path, check_same_thread=False)
        # Rows can be read by column name, for example row["salt"].
        self._conn.row_factory = sqlite3.Row
        # Only one thread may use the connection at a time.
        self._lock = threading.Lock()

    def init_db(self):
        """Enable WAL mode and create tables if they do not exist."""
        with self._lock:
            # WAL mode: reading does not block writing, and the reverse.
            self._conn.execute("PRAGMA journal_mode=WAL;")
            # IF NOT EXISTS in SCHEMA makes a second call harmless.
            self._conn.executescript(SCHEMA)
            # A table that already existed is not changed by CREATE TABLE IF NOT EXISTS,
            # so check its columns and add role if it is missing.
            columns = [row["name"] for row in self._conn.execute("PRAGMA table_info(users)")]
            if "role" not in columns:
                # Existing users get the default role 'user'.
                self._conn.execute(ADD_ROLE_COLUMN)
            self._conn.commit()

    def register_user(self, username, salt, password_hash):
        """Insert a new user. Return False if the username already exists."""
        with self._lock:
            try:
                # failed_attempts and lockout_until start at their default value 0.
                self._conn.execute(
                    "INSERT INTO users (username, salt, password_hash) VALUES (?, ?, ?)",
                    (username, salt, password_hash),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:
                # username is the PRIMARY KEY, so a second insert with the same name fails.
                return False

    def user_exists(self, username):
        """Return True if the username is registered."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM users WHERE username = ?", (username,)
            ).fetchone()
            return row is not None

    def get_user(self, username):
        """Return the user row as a dict, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT username, salt, password_hash, failed_attempts, lockout_until "
                "FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            # dict(row) turns the sqlite3.Row into a normal dictionary.
            return dict(row) if row is not None else None

    def update_login_status(self, username, failed_attempts, lockout_until):
        """Store the failed-login counter and lockout time."""
        with self._lock:
            self._conn.execute(
                "UPDATE users SET failed_attempts = ?, lockout_until = ? WHERE username = ?",
                (failed_attempts, lockout_until, username),
            )
            self._conn.commit()

    def save_message(self, msg_id, sender, receiver, timestamp, payload, created_at):
        """Store a message. Return False if msg_id was already stored (duplicate)."""
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO messages (msg_id, sender, receiver, timestamp, payload, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (msg_id, sender, receiver, timestamp, payload, created_at),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError as exc:
                # msg_id is UNIQUE: the same message was sent again after a lost ACK.
                # The server then sends the ACK again but does not broadcast the message.
                if "messages.msg_id" in str(exc):
                    return False
                # Any other error (for example a missing value) is a real bug: do not hide it.
                raise

    def get_recent_history(self, username, limit=HISTORY_LIMIT):
        """Return the last `limit` messages visible to username, oldest first."""
        with self._lock:
            # Visible = group messages (receiver '') + private messages the user sent or received.
            # Newest first, so LIMIT keeps the most recent ones. id breaks ties in created_at.
            rows = self._conn.execute(
                "SELECT msg_id, sender, receiver, timestamp, payload FROM messages "
                "WHERE receiver = '' OR sender = ? OR receiver = ? "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (username, username, limit),
            ).fetchall()
        # Reverse to oldest first, the order the chat window shows them.
        return [dict(row) for row in reversed(rows)]

    def get_role(self, username):
        """Return the user's role ("admin", "user" or "viewer"), or None if the user does not exist."""
        with self._lock:
            row = self._conn.execute(
                "SELECT role FROM users WHERE username = ?", (username,)
            ).fetchone()
            return row["role"] if row is not None else None

    def set_role(self, username, role):
        """Change the user's role. Return False if the user does not exist."""
        # The server checks the role with validate_packet first; this is a second guard
        # so that a wrong value can never be stored in the database.
        if role not in ROLES:
            raise ValueError(f"unknown role: {role!r}")
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE users SET role = ? WHERE username = ?", (role, username)
            )
            self._conn.commit()
            # rowcount = number of changed rows: 0 means there is no such user.
            return cursor.rowcount == 1

    def count_messages(self):
        """Return the number of stored messages (used by the stress test)."""
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]

    def close(self):
        """Close the connection."""
        with self._lock:
            self._conn.close()

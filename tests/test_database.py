"""Unit tests for database.py.

Owner: Group 1
Planned tests (GOREVLER.md section 3 and 5): Register, get_user, duplicate msg_id, history visibility, SQL injection text.
Run all tests from the repository root:  python -m unittest discover tests -v
"""

import sqlite3
import unittest

from database import Database
from protocol import SALT_BYTES, new_msg_id

# Fixed bytes instead of a real PBKDF2 hash: these tests check storage, not hashing,
# and a real hash would make every test about 0.1 s slower.
SALT = b"s" * SALT_BYTES
PASSWORD_HASH = b"h" * 32


class TestDatabase(unittest.TestCase):

    def setUp(self):
        """Give every test a new, empty in-memory database (no file on disk)."""
        self.db = Database(":memory:")
        self.db.init_db()

    def tearDown(self):
        self.db.close()

    def test_register_user(self):
        """Test 1: a new user returns True; the same username again returns False."""
        self.assertTrue(self.db.register_user("ali", SALT, PASSWORD_HASH))
        self.assertFalse(self.db.register_user("ali", SALT, PASSWORD_HASH))
        self.assertTrue(self.db.user_exists("ali"))
        self.assertFalse(self.db.user_exists("veli"))

    def test_get_user(self):
        """Test 2: get_user returns the stored fields; an unknown user gives None."""
        self.db.register_user("ali", SALT, PASSWORD_HASH)
        user = self.db.get_user("ali")
        self.assertEqual(user, {
            "username": "ali",
            "salt": SALT,
            "password_hash": PASSWORD_HASH,
            "failed_attempts": 0,
            "lockout_until": 0,
        })
        self.assertIsNone(self.db.get_user("veli"))

        # update_login_status is what check_login (security.py) uses for the lockout.
        self.db.update_login_status("ali", 3, 1060.0)
        user = self.db.get_user("ali")
        self.assertEqual(user["failed_attempts"], 3)
        self.assertEqual(user["lockout_until"], 1060.0)

    def test_duplicate_msg_id(self):
        """Test 3: the same msg_id saved twice returns False and is stored only once (R1)."""
        msg_id = new_msg_id()
        self.assertTrue(self.db.save_message(msg_id, "ali", "", "14:32:05", "Merhaba", 1000.0))
        # The client resends the same message because the ACK was lost.
        self.assertFalse(self.db.save_message(msg_id, "ali", "", "14:32:10", "Merhaba", 1005.0))
        self.assertEqual(self.db.count_messages(), 1)

    def test_other_integrity_error_is_raised(self):
        """A missing value is a bug, not a duplicate: save_message must not hide it."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save_message(new_msg_id(), None, "", "14:32:05", "Merhaba", 1000.0)
        self.assertEqual(self.db.count_messages(), 0)

    def test_history_visibility_and_order(self):
        """Test 4: history has group + own private messages, oldest first; others' private ones are hidden."""
        messages = [
            # (sender, receiver, payload, created_at)   receiver "" = group chat
            ("ali", "", "group 1", 1.0),
            ("ayse", "ali", "ayse to ali", 2.0),
            ("ali", "mehmet", "ali to mehmet", 3.0),
            ("ayse", "mehmet", "ayse to mehmet", 4.0),  # ali must not see this one
            ("mehmet", "", "group 2", 5.0),
        ]
        # Saved in a mixed order on purpose: the result must be sorted by created_at.
        for sender, receiver, payload, created_at in reversed(messages):
            self.db.save_message(new_msg_id(), sender, receiver, "12:00:00", payload, created_at)

        history = self.db.get_recent_history("ali")
        self.assertEqual([m["payload"] for m in history],
                         ["group 1", "ayse to ali", "ali to mehmet", "group 2"])
        # Only the five fields of the HISTORY packet (PROTOKOL.md 3.2).
        self.assertEqual(set(history[0]), {"msg_id", "sender", "receiver", "timestamp", "payload"})

        # limit keeps the newest messages, still oldest first.
        recent = self.db.get_recent_history("ali", limit=2)
        self.assertEqual([m["payload"] for m in recent], ["ali to mehmet", "group 2"])

    def test_sql_injection_text_is_stored_as_text(self):
        """Test 5: SQL inside a message is saved as plain text and the tables survive (S4)."""
        self.db.register_user("ali", SALT, PASSWORD_HASH)
        attack = "x'); DROP TABLE users;--"

        self.assertTrue(self.db.save_message(new_msg_id(), "ali", "", "14:32:05", attack, 1000.0))

        # The text comes back exactly as it was sent.
        self.assertEqual(self.db.get_recent_history("ali")[0]["payload"], attack)
        # The users table still exists and still has ali.
        self.assertTrue(self.db.user_exists("ali"))
        # The same trick in a username field only finds nothing.
        self.assertIsNone(self.db.get_user("x' OR '1'='1"))


if __name__ == "__main__":
    unittest.main()

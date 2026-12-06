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


if __name__ == "__main__":
    unittest.main()

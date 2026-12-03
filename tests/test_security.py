"""Unit tests for security.py.

Owner: Group 2
Planned tests (GOREVLER.md section 3 and 5): Hash/verify, lockout, sanitize, validate_packet.
Run all tests from the repository root:  python -m unittest discover tests -v
"""

import unittest

from protocol import PASSWORD_MAX, PASSWORD_MIN, SALT_BYTES
from security import hash_password, validate_password, validate_username, verify_password


class TestPasswordHash(unittest.TestCase):

    def test_verify(self):
        """Correct password is accepted, wrong one is rejected."""
        salt, pw_hash = hash_password("gizli123")
        self.assertTrue(verify_password("gizli123", salt, pw_hash))
        self.assertFalse(verify_password("gizli124", salt, pw_hash))

    def test_salt(self):
        """Same password hashed twice gives different hashes."""
        salt1, hash1 = hash_password("gizli123")
        salt2, hash2 = hash_password("gizli123")
        self.assertEqual(len(salt1), SALT_BYTES)
        self.assertNotEqual(salt1, salt2)
        self.assertNotEqual(hash1, hash2)


class TestCredentials(unittest.TestCase):

    def test_username(self):
        """Username rules, SERVER is reserved."""
        for name in ["ali", "ayse_42", "a" * 20]:
            self.assertTrue(validate_username(name))
        for name in ["ab", "a" * 21, "ali veli", "ayşe", "SERVER", "server"]:
            self.assertFalse(validate_username(name))

    def test_password(self):
        """Password length must be within the limits."""
        self.assertTrue(validate_password("a" * PASSWORD_MIN))
        self.assertTrue(validate_password("a" * PASSWORD_MAX))
        self.assertFalse(validate_password("a" * (PASSWORD_MIN - 1)))
        self.assertFalse(validate_password("a" * (PASSWORD_MAX + 1)))


if __name__ == "__main__":
    unittest.main()

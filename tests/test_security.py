"""Unit tests for security.py.

Owner: Group 2
Planned tests (GOREVLER.md section 3 and 5): Hash/verify, lockout, sanitize, validate_packet.
Run all tests from the repository root:  python -m unittest discover tests -v
"""

import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

from protocol import LOCKOUT_SEC, MAX_FAILED_LOGINS, PASSWORD_MAX, PASSWORD_MIN, SALT_BYTES
from security import (
    check_login, create_client_ssl_context, create_server_ssl_context, hash_password,
    validate_password, validate_username, verify_password,
)


class FakeDB:
    """Minimal stand-in for database.Database until Group 1 merges it."""

    def __init__(self):
        self.users = {}

    def add_user(self, username, password):
        """Store a user with a real PBKDF2 hash."""
        salt, pw_hash = hash_password(password)
        self.users[username] = {"username": username, "salt": salt, "password_hash": pw_hash,
                                "failed_attempts": 0, "lockout_until": 0}

    def get_user(self, username):
        """Return a copy of the user row or None."""
        user = self.users.get(username)
        return dict(user) if user else None

    def update_login_status(self, username, failed_attempts, lockout_until):
        """Save the counter and lockout time."""
        self.users[username].update(failed_attempts=failed_attempts, lockout_until=lockout_until)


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



class TestCheckLogin(unittest.TestCase):

    def setUp(self):
        self.db = FakeDB()
        self.db.add_user("ali", "gizli123")
        self.now = 1000.0

    def test_lockout(self):
        """Account is locked after too many failures and opens again later."""
        for _ in range(MAX_FAILED_LOGINS - 1):
            self.assertEqual(check_login(self.db, "ali", "yanlis1", self.now), "LOGIN_FAIL")
        self.assertEqual(check_login(self.db, "ali", "yanlis1", self.now), "LOCKED")
        self.assertEqual(check_login(self.db, "ali", "gizli123", self.now), "LOCKED")
        later = self.now + LOCKOUT_SEC + 1
        self.assertEqual(check_login(self.db, "ali", "gizli123", later), "OK")

    def test_success_resets_counter(self):
        """A correct password clears earlier failures."""
        check_login(self.db, "ali", "yanlis1", self.now)
        self.assertEqual(check_login(self.db, "ali", "gizli123", self.now), "OK")
        self.assertEqual(self.db.get_user("ali")["failed_attempts"], 0)

    def test_unknown_user(self):
        """Unknown user gets the same answer as a wrong password."""
        self.assertEqual(check_login(self.db, "veli", "gizli123", self.now), "LOGIN_FAIL")

    def test_non_string_input(self):
        """Non-string username or password is rejected without crashing."""
        self.assertEqual(check_login(self.db, 123, "gizli123", self.now), "LOGIN_FAIL")
        self.assertEqual(check_login(self.db, "ali", None, self.now), "LOGIN_FAIL")


@unittest.skipUnless(shutil.which("openssl"), "openssl not found")
class TestTLS(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cert = os.path.join(cls.tmp.name, "cert.pem")
        cls.key = os.path.join(cls.tmp.name, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-keyout", cls.key, "-out", cls.cert, "-days", "1",
                        "-subj", "/CN=RelayHub"], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_handshake(self):
        """Client and server agree on TLS 1.3 and exchange data."""
        server_ctx = create_server_ssl_context(self.cert, self.key)
        client_ctx = create_client_ssl_context(self.cert)
        server_sock, client_sock = socket.socketpair()

        def echo():
            with server_ctx.wrap_socket(server_sock, server_side=True) as conn:
                conn.sendall(conn.recv(64))

        thread = threading.Thread(target=echo)
        thread.start()
        with client_ctx.wrap_socket(client_sock) as conn:
            self.assertEqual(conn.version(), "TLSv1.3")
            conn.sendall(b"merhaba")
            self.assertEqual(conn.recv(64), b"merhaba")
        thread.join()


if __name__ == "__main__":
    unittest.main()

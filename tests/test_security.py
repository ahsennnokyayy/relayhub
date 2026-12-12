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

from protocol import (
    DEFAULT_ROLE, LOCKOUT_SEC, MAX_FAILED_LOGINS, MAX_TEXT_CHARS, PASSWORD_MAX, PASSWORD_MIN,
    RATE_LIMIT_PER_SEC, ROLES, SALT_BYTES, make_packet, new_msg_id,
)
from security import (
    RateLimiter, check_login, check_permission, create_client_ssl_context,
    create_server_ssl_context,
    hash_password, sanitize_text, validate_packet, validate_password, validate_username,
    verify_password,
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


class TestPacketValidation(unittest.TestCase):

    def chat(self, text="Merhaba", **kwargs):
        """Return a valid MSG_BROADCAST packet."""
        return make_packet("MSG_BROADCAST", sender="ali", payload=text, msg_id=new_msg_id(), **kwargs)

    def login(self, payload):
        """Return a LOGIN packet with the given payload."""
        return make_packet("LOGIN", payload=payload)

    def test_sanitize(self):
        """Test 5: bidi/format and control characters are removed, spaces trimmed."""
        self.assertEqual(sanitize_text("abc\u202edef"), "abcdef")
        self.assertEqual(sanitize_text("a\u200bb\u2066c\u2069"), "abc")
        self.assertEqual(sanitize_text("  Merhaba çğış 😀\n"), "Merhaba çğış 😀")
        only_control = "\x00\x07\u202e\u200b"
        self.assertEqual(sanitize_text(only_control), "")
        self.assertEqual(validate_packet(self.chat(only_control), True), (False, "BAD_PACKET"))

    def test_valid_packets(self):
        """Normal chat, private, login and ping packets are accepted."""
        self.assertEqual(validate_packet(self.chat(), True), (True, ""))
        private = make_packet("MSG_PRIVATE", payload="selam", receiver="veli", msg_id=new_msg_id())
        self.assertEqual(validate_packet(private, True), (True, ""))
        login = self.login({"username": "ali", "password": "gizli123", "mode": "login"})
        self.assertEqual(validate_packet(login, False), (True, ""))
        self.assertEqual(validate_packet(make_packet("PING"), False), (True, ""))

    def test_validate_packet(self):
        """Test 6: missing field, unknown type, 1025 characters, message before login."""
        missing = self.chat()
        del missing["msg_id"]
        self.assertEqual(validate_packet(missing, True), (False, "BAD_PACKET"))
        self.assertEqual(validate_packet(make_packet("HACK"), True), (False, "BAD_PACKET"))
        too_long = self.chat("a" * (MAX_TEXT_CHARS + 1))
        self.assertEqual(validate_packet(too_long, True), (False, "BAD_PACKET"))
        self.assertEqual(validate_packet(self.chat("a" * MAX_TEXT_CHARS), True), (True, ""))
        self.assertEqual(validate_packet(self.chat(), False), (False, "NOT_AUTH"))

    def test_bad_fields(self):
        """Wrong field types, bad msg_id and empty private receiver are rejected."""
        cases = [
            self.chat(timestamp=5),
            make_packet("MSG_BROADCAST", payload="x", msg_id="123"),
            make_packet("MSG_BROADCAST", payload={"text": "x"}, msg_id=new_msg_id()),
            make_packet("MSG_PRIVATE", payload="x", msg_id=new_msg_id()),
            "not a dict",
        ]
        for pkt in cases:
            with self.subTest(pkt=pkt):
                self.assertEqual(validate_packet(pkt, True), (False, "BAD_PACKET"))

    def test_bad_login(self):
        """LOGIN needs string username/password and a known mode."""
        cases = [
            "ali",
            {"username": "ali", "password": None, "mode": "login"},
            {"username": 42, "password": "gizli123", "mode": "login"},
            {"username": "ali", "password": "gizli123"},
            {"username": "ali", "password": "gizli123", "mode": "admin"},
            {"username": "ali", "password": "gizli123", "mode": []},
            {"username": "ali", "password": "gizli123", "mode": {"x": 1}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self.assertEqual(validate_packet(self.login(payload), False), (False, "BAD_PACKET"))

    def test_lone_surrogate(self):
        """Strings that cannot be encoded as UTF-8 are rejected everywhere."""
        bad = "\ud800"
        private = make_packet("MSG_PRIVATE", payload="selam", receiver=bad, msg_id=new_msg_id())
        cases = [
            (self.chat("merhaba" + bad), True),
            (private, True),
            (self.login({"username": bad, "password": "gizli123", "mode": "login"}), False),
            (self.login({"username": "ali", "password": bad, "mode": "login"}), False),
        ]
        for pkt, auth in cases:
            with self.subTest(pkt=pkt):
                self.assertEqual(validate_packet(pkt, auth), (False, "BAD_PACKET"))

    def test_string_payload_types(self):
        """PING, HISTORY and LOGOUT need a string payload; LOGOUT may carry a reason."""
        for ptype in ("PING", "HISTORY", "LOGOUT"):
            with self.subTest(ptype=ptype):
                self.assertEqual(validate_packet(make_packet(ptype, payload={}), True),
                                 (False, "BAD_PACKET"))
        self.assertEqual(validate_packet(make_packet("LOGOUT", payload="bye"), True), (True, ""))


class TestRateLimiter(unittest.TestCase):

    def test_limit_and_refill(self):
        """Only RATE_LIMIT_PER_SEC messages pass in one second; tokens come back later."""
        limiter = RateLimiter()
        now = 100.0
        results = [limiter.allow(now) for _ in range(RATE_LIMIT_PER_SEC + 1)]
        self.assertEqual(results, [True] * RATE_LIMIT_PER_SEC + [False])
        self.assertTrue(limiter.allow(now + 1.0 / RATE_LIMIT_PER_SEC))
        self.assertFalse(limiter.allow(now + 1.0 / RATE_LIMIT_PER_SEC))
        later = [limiter.allow(now + 2) for _ in range(RATE_LIMIT_PER_SEC + 1)]
        self.assertEqual(later, [True] * RATE_LIMIT_PER_SEC + [False])

    def test_flood(self):
        """50 messages in one second: only RATE_LIMIT_PER_SEC get through (S5)."""
        limiter = RateLimiter()
        allowed = sum(limiter.allow(10.0 + i / 50) for i in range(50))
        self.assertLessEqual(allowed, RATE_LIMIT_PER_SEC * 2)
        self.assertLess(allowed, 50)


class TestRoles(unittest.TestCase):

    def kick(self, target="veli", reason=""):
        """Return a KICK packet."""
        return make_packet("KICK", receiver=target, payload=reason)

    def set_role(self, target="veli", role="viewer"):
        """Return a SET_ROLE packet."""
        return make_packet("SET_ROLE", receiver=target, payload=role)

    def test_permissions(self):
        """viewer only reads, user also chats, admin can also KICK and SET_ROLE."""
        self.assertIn(DEFAULT_ROLE, ROLES)
        for role in ROLES:
            for action in ("HISTORY", "PING", "LOGOUT"):
                with self.subTest(role=role, action=action):
                    self.assertTrue(check_permission(role, action))
        for action in ("MSG_BROADCAST", "MSG_PRIVATE"):
            with self.subTest(action=action):
                self.assertFalse(check_permission("viewer", action))
                self.assertTrue(check_permission("user", action))
                self.assertTrue(check_permission("admin", action))
        for action in ("KICK", "SET_ROLE"):
            with self.subTest(action=action):
                self.assertFalse(check_permission("viewer", action))
                self.assertFalse(check_permission("user", action))
                self.assertTrue(check_permission("admin", action))

    def test_unknown_role_or_action(self):
        """Unknown, empty or non-string roles and unknown actions are refused."""
        for role in ("moderator", "root", "", None, ["admin"], "Admin"):
            with self.subTest(role=role):
                self.assertFalse(check_permission(role, "MSG_BROADCAST"))
        self.assertFalse(check_permission("admin", "SHUTDOWN"))
        self.assertFalse(check_permission("admin", "LOGIN"))
        self.assertFalse(check_permission("admin", ["KICK"]))

    def test_valid_admin_packets(self):
        """KICK with or without a reason and SET_ROLE to every role are accepted."""
        self.assertEqual(validate_packet(self.kick(), True), (True, ""))
        self.assertEqual(validate_packet(self.kick(reason="spam"), True), (True, ""))
        for role in ROLES:
            with self.subTest(role=role):
                self.assertEqual(validate_packet(self.set_role(role=role), True), (True, ""))

    def test_bad_admin_packets(self):
        """Invalid target name (validate_username), unknown role and long reason are rejected."""
        cases = [
            self.kick(target=""),
            self.kick(target="server"),
            self.kick(target="SERVER "),
            self.kick(target="   "),
            self.kick(target="ab"),
            self.kick(target="a" * 500),
            self.kick(target="ayşe"),
            self.set_role(target="SERVER"),
            self.set_role(target="ab"),
            self.kick(reason="a" * (MAX_TEXT_CHARS + 1)),
            make_packet("KICK", receiver="veli", payload={"reason": "x"}),
            self.set_role(target=""),
            self.set_role(role="root"),
            self.set_role(role="moderator"),
            self.set_role(role=""),
            make_packet("SET_ROLE", receiver="veli", payload=["admin"]),
            self.set_role(target="\ud800"),
        ]
        for pkt in cases:
            with self.subTest(pkt=pkt):
                self.assertEqual(validate_packet(pkt, True), (False, "BAD_PACKET"))

    def test_admin_packets_need_login(self):
        """KICK and SET_ROLE before login get NOT_AUTH."""
        self.assertEqual(validate_packet(self.kick(), False), (False, "NOT_AUTH"))
        self.assertEqual(validate_packet(self.set_role(), False), (False, "NOT_AUTH"))


if __name__ == "__main__":
    unittest.main()

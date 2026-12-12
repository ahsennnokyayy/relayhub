"""Password hashing, login lockout, input validation and TLS helpers.

Owner: Group 2 (Zeynep Selin Buyruk & Damla Demirbilek)
Contract: PROTOKOL.md section 6.3, Phase 1 report section 3.1.7.
"""

import hashlib
import hmac
import os
import re
import ssl
import time
import unicodedata

from protocol import (
    CLIENT_TYPES, LOCKOUT_SEC, MAX_FAILED_LOGINS, MAX_TEXT_CHARS,
    PASSWORD_MAX, PASSWORD_MIN, PBKDF2_ITERATIONS, RATE_LIMIT_PER_SEC, ROLES,
    SALT_BYTES, SERVER_NAME, USERNAME_PATTERN, PACKET_FIELDS, new_msg_id,
)

_DUMMY_SALT = bytes(SALT_BYTES)

# msg_id length is taken from new_msg_id() so no number is hard-coded here.
_MSG_ID_LEN = len(new_msg_id())
_HEX_DIGITS = frozenset("0123456789abcdef")
_STRIPPED_CATEGORIES = ("Cc", "Cf")
_PRE_LOGIN_TYPES = {"LOGIN", "PING"}
_CHAT_TYPES = {"MSG_BROADCAST", "MSG_PRIVATE"}
_LOGIN_MODES = {"login", "register"}
_ADMIN_TYPES = {"KICK", "SET_ROLE"}

# Which client packet types each role may send (checked only after login).
# viewer only reads, user also chats, admin can also kick and change roles.
_VIEWER_ACTIONS = frozenset({"HISTORY", "PING", "LOGOUT"})
_USER_ACTIONS = _VIEWER_ACTIONS | _CHAT_TYPES
_PERMISSIONS = {
    "viewer": _VIEWER_ACTIONS,
    "user": _USER_ACTIONS,
    "admin": _USER_ACTIONS | _ADMIN_TYPES,
}


def hash_password(password, salt=None):
    """Return (salt, hash) using PBKDF2-HMAC-SHA256."""
    salt = salt or os.urandom(SALT_BYTES)
    pw_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return salt, pw_hash


def verify_password(password, salt, stored_hash):
    """Return True if the password matches the stored hash (constant time)."""
    _, pw_hash = hash_password(password, salt)
    return hmac.compare_digest(pw_hash, stored_hash)


def validate_username(name):
    """Return True if the username follows the naming rules."""
    if not isinstance(name, str) or name.upper() == SERVER_NAME:
        return False
    return re.fullmatch(USERNAME_PATTERN, name) is not None


def validate_password(pw):
    """Return True if the password length is acceptable."""
    return isinstance(pw, str) and PASSWORD_MIN <= len(pw) <= PASSWORD_MAX


def check_login(db, username, password, now=None):
    """Check credentials and apply the lockout rule. Return "OK", "LOGIN_FAIL" or "LOCKED"."""
    if not isinstance(username, str) or not isinstance(password, str):
        return "LOGIN_FAIL"
    now = time.time() if now is None else now
    user = db.get_user(username)
    if user is None:
        verify_password(password, _DUMMY_SALT, b"")  # same cost as a real check
        return "LOGIN_FAIL"
    if user["lockout_until"] > now:
        return "LOCKED"
    if verify_password(password, user["salt"], user["password_hash"]):
        db.update_login_status(username, 0, 0)
        return "OK"
    failed = user["failed_attempts"] + 1
    if failed >= MAX_FAILED_LOGINS:
        db.update_login_status(username, 0, now + LOCKOUT_SEC)
        return "LOCKED"
    db.update_login_status(username, failed, user["lockout_until"])
    return "LOGIN_FAIL"


def sanitize_text(text):
    """Remove control and bidirectional/format characters and trim whitespace."""
    kept = (ch for ch in text if unicodedata.category(ch) not in _STRIPPED_CATEGORIES)
    return "".join(kept).strip()


def _is_msg_id(value):
    """Return True if value looks like a uuid4().hex message id."""
    return len(value) == _MSG_ID_LEN and set(value) <= _HEX_DIGITS


def _is_utf8_str(value):
    """Return True if value is a str that can be encoded as UTF-8 (no lone surrogates)."""
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def validate_packet(pkt, authenticated):
    """Return (ok, status_code) for a packet received by the server.

    status_code is "" when the packet is valid, otherwise "BAD_PACKET" or "NOT_AUTH".
    Only the packet shape is checked here; whether the sender's role may send
    KICK or SET_ROLE is decided by check_permission().
    """
    if not isinstance(pkt, dict) or any(field not in pkt for field in PACKET_FIELDS):
        return False, "BAD_PACKET"
    for field in PACKET_FIELDS:
        if field != "payload" and not _is_utf8_str(pkt[field]):
            return False, "BAD_PACKET"

    ptype = pkt["type"]
    if ptype not in CLIENT_TYPES:
        return False, "BAD_PACKET"
    if not authenticated and ptype not in _PRE_LOGIN_TYPES:
        return False, "NOT_AUTH"

    payload = pkt["payload"]
    if ptype == "LOGIN":
        if not isinstance(payload, dict):
            return False, "BAD_PACKET"
        if not all(_is_utf8_str(payload.get(key)) for key in ("username", "password", "mode")):
            return False, "BAD_PACKET"
        if payload["mode"] not in _LOGIN_MODES:
            return False, "BAD_PACKET"
        return True, ""

    # Every other client packet carries a string payload ("" or text).
    if not _is_utf8_str(payload):
        return False, "BAD_PACKET"

    if ptype in _CHAT_TYPES:
        if not _is_msg_id(pkt["msg_id"]):
            return False, "BAD_PACKET"
        if not 1 <= len(sanitize_text(payload)) <= MAX_TEXT_CHARS:
            return False, "BAD_PACKET"
        if ptype == "MSG_PRIVATE" and not pkt["receiver"]:
            return False, "BAD_PACKET"

    if ptype in _ADMIN_TYPES:
        if not validate_username(pkt["receiver"]):
            return False, "BAD_PACKET"
        if ptype == "SET_ROLE" and payload not in ROLES:
            return False, "BAD_PACKET"
        if ptype == "KICK" and len(sanitize_text(payload)) > MAX_TEXT_CHARS:
            return False, "BAD_PACKET"

    return True, ""


def check_permission(role, action):
    """Return True if a user with `role` may send a packet of type `action`.

    Call it only after login: LOGIN is not listed because it is sent before the
    role is known. Unknown roles or actions are refused.
    """
    if not isinstance(role, str) or not isinstance(action, str):
        return False
    return action in _PERMISSIONS.get(role, ())


class RateLimiter:
    """Token bucket allowing `rate` messages per `per` seconds."""

    def __init__(self, rate=RATE_LIMIT_PER_SEC, per=1.0):
        self.rate = rate
        self.per = per
        self.tokens = float(rate)
        self.last = None

    def allow(self, now=None):
        """Return True and consume a token if one is available."""
        now = time.monotonic() if now is None else now
        if self.last is not None:
            elapsed = max(0.0, now - self.last)
            self.tokens = min(float(self.rate), self.tokens + elapsed * self.rate / self.per)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


def create_server_ssl_context(certfile, keyfile):
    """Return a server SSLContext that requires TLS 1.3."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(certfile, keyfile)
    return ctx


def create_client_ssl_context(cafile):
    """Return a client SSLContext that requires TLS 1.3 and trusts cafile."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False  # LAN clients connect by IP address
    ctx.load_verify_locations(cafile)
    return ctx

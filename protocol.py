"""Shared protocol constants and packet helpers for RelayHub.

Owner: Group 2 (Zeynep Selin Buyruk & Damla Demirbilek)
Contract: PROTOKOL.md sections 2, 3, 5 and 6.1.
Do NOT change constant values or function signatures without the team leader's approval.
"""

import json
import time
import uuid

# --- Network --------------------------------------------------------------
DEFAULT_PORT = 5000
MAX_LINE_BYTES = 8192
MAX_TEXT_CHARS = 1024
RECV_BUFSIZE = 4096
HISTORY_LIMIT = 50

# --- Server limits --------------------------------------------------------
MAX_CLIENTS = 50
MAX_PER_IP = 5
RATE_LIMIT_PER_SEC = 5
LOGIN_TIMEOUT_SEC = 10

# --- Reliability ----------------------------------------------------------
PING_INTERVAL_SEC = 15
IDLE_TIMEOUT_SEC = 45
ACK_TIMEOUT_SEC = 5
MAX_RETRIES = 3
BACKOFF_STEPS = [1, 2, 4, 8, 16, 30]
BACKOFF_JITTER = 0.20

# --- Security -------------------------------------------------------------
PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
MAX_FAILED_LOGINS = 5
LOCKOUT_SEC = 60
USERNAME_PATTERN = r"^[A-Za-z0-9_]{3,20}$"
PASSWORD_MIN, PASSWORD_MAX = 6, 128

# --- Packet types ---------------------------------------------------------
CLIENT_TYPES = {"LOGIN", "MSG_BROADCAST", "MSG_PRIVATE", "HISTORY", "PING", "LOGOUT"}
SERVER_TYPES = {"STATUS", "ACK", "PONG", "HISTORY", "MSG_BROADCAST", "MSG_PRIVATE"}
PACKET_FIELDS = ("type", "sender", "receiver", "timestamp", "payload", "msg_id")
SERVER_NAME = "SERVER"


class ProtocolError(Exception):
    """Raised when a line cannot be turned into a valid packet."""

    def __init__(self, code, msg=""):
        super().__init__(msg or code)
        self.code = code


def new_msg_id():
    """Return a new unique message id (32 hex characters)."""
    raise NotImplementedError("Group 2")


def now_hhmmss():
    """Return the current local time as HH:MM:SS."""
    raise NotImplementedError("Group 2")


def make_packet(type, sender="", receiver="", payload="", msg_id="", timestamp=None):
    """Return a packet dict that always contains all six fields."""
    raise NotImplementedError("Group 2")


def status_packet(code, text="", users=None):
    """Return a STATUS packet sent by the server."""
    raise NotImplementedError("Group 2")


def encode_packet(pkt):
    """Serialize a packet to one UTF-8 JSON line ending with a newline."""
    raise NotImplementedError("Group 2")


def decode_line(line):
    """Parse one line (bytes, without the newline) into a packet dict."""
    raise NotImplementedError("Group 2")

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
MSG_ID_LEN = 32          # length of uuid4().hex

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
CLIENT_TYPES = {"LOGIN", "MSG_BROADCAST", "MSG_PRIVATE", "HISTORY", "PING", "LOGOUT",
                "KICK", "SET_ROLE"}
SERVER_TYPES = {"STATUS", "ACK", "PONG", "HISTORY", "MSG_BROADCAST", "MSG_PRIVATE"}
PACKET_FIELDS = ("type", "sender", "receiver", "timestamp", "payload", "msg_id")
SERVER_NAME = "SERVER"

# --- Roles ----------------------------------------------------------------
# KICK:     receiver = user to remove, payload = reason ("" allowed)
# SET_ROLE: receiver = user to change, payload = new role (one of ROLES)
ROLES = ("admin", "user", "viewer")
DEFAULT_ROLE = "user"
FORBIDDEN = "FORBIDDEN"          # STATUS code: sender's role may not do this (e.g. viewer chat)
ROLE_CHANGED = "ROLE_CHANGED"    # STATUS code: a user's role was changed


class ProtocolError(Exception):
    """Raised when a line cannot be turned into a valid packet."""

    def __init__(self, code, msg=""):
        super().__init__(msg or code)
        self.code = code


def new_msg_id():
    """Return a new unique message id (32 hex characters)."""
    return uuid.uuid4().hex


def now_hhmmss():
    """Return the current local time as HH:MM:SS."""
    return time.strftime("%H:%M:%S")


def make_packet(type, sender="", receiver="", payload="", msg_id="", timestamp=None):
    """Return a packet dict that always contains all six fields."""
    return {
        "type": type,
        "sender": sender,
        "receiver": receiver,
        "timestamp": now_hhmmss() if timestamp is None else timestamp,
        "payload": payload,
        "msg_id": msg_id,
    }


def status_packet(code, text="", users=None):
    """Return a STATUS packet sent by the server."""
    payload = {"code": code, "text": text, "users": list(users) if users else []}
    return make_packet("STATUS", sender=SERVER_NAME, payload=payload)


def encode_packet(pkt):
    """Serialize a packet to one UTF-8 JSON line ending with a newline.

    Raises ProtocolError("LINE_TOO_LONG") if the line, without the trailing
    newline, is longer than MAX_LINE_BYTES.
    """
    try:
        body = json.dumps(pkt, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError("BAD_JSON", str(exc)) from exc
    if len(body) > MAX_LINE_BYTES:
        raise ProtocolError(
            "LINE_TOO_LONG", f"packet is {len(body)} bytes, limit is {MAX_LINE_BYTES}"
        )
    return body + b"\n"


def decode_line(line):
    """Parse one line (bytes, without the newline) into a packet dict.

    Raises ProtocolError("LINE_TOO_LONG") for oversized lines and
    ProtocolError("BAD_JSON") for invalid UTF-8, invalid JSON or non-object JSON.
    """
    line = line.rstrip(b"\r\n")
    if len(line) > MAX_LINE_BYTES:
        raise ProtocolError(
            "LINE_TOO_LONG", f"line is {len(line)} bytes, limit is {MAX_LINE_BYTES}"
        )
    try:
        pkt = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProtocolError("BAD_JSON", str(exc)) from exc
    if not isinstance(pkt, dict):
        raise ProtocolError("BAD_JSON", "packet must be a JSON object")
    return pkt


def history_packets(messages):
    """Split a HISTORY message list into as few HISTORY packets as fit in MAX_LINE_BYTES.

    Order is kept (oldest first). An empty list gives one packet with an empty list,
    so the client always receives at least one HISTORY packet.
    """
    packets = []
    current = []
    for msg in messages:
        candidate = current + [msg]
        pkt = make_packet("HISTORY", sender=SERVER_NAME, payload=candidate)
        if current and _encoded_size(pkt) > MAX_LINE_BYTES:
            packets.append(make_packet("HISTORY", sender=SERVER_NAME, payload=current))
            current = [msg]
        else:
            current = candidate
    packets.append(make_packet("HISTORY", sender=SERVER_NAME, payload=current))
    for pkt in packets:
        encode_packet(pkt)  # raises LINE_TOO_LONG if a single message cannot fit
    return packets


def _encoded_size(pkt):
    """Return the size in bytes of the encoded line without the newline."""
    return len(json.dumps(pkt, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

"""Framing, acknowledgement/retry, duplicate filtering, heartbeat and backoff.

Owner: Group 3 (Ece Sude Öztürk & Rana Kaplan)
Contract: PROTOKOL.md section 6.4, Phase 1 report section 3.1.6.
All time-based logic receives `now` as a parameter so it can be unit tested.
"""

import random
import threading
import time
from collections import OrderedDict

from protocol import (
    ACK_TIMEOUT_SEC, BACKOFF_JITTER, BACKOFF_STEPS, IDLE_TIMEOUT_SEC,
    MAX_LINE_BYTES, MAX_RETRIES, PING_INTERVAL_SEC, ProtocolError,
    decode_line, encode_packet,
)


def send_packet(sock, pkt, send_lock=None):
    """Encode pkt and send it completely with sendall(), under send_lock if given."""
    data = encode_packet(pkt)
    if send_lock is not None:
        with send_lock:
            sock.sendall(data)
    else:
        sock.sendall(data)


class PacketBuffer:
    """Collects received bytes and returns complete packets split on newline."""

    def __init__(self):
        """Create an empty byte buffer."""
        self._buf = bytearray()

    def feed(self, data):
        """Add bytes; return a list of dicts (or ProtocolError for bad JSON lines).

        Raises ProtocolError("LINE_TOO_LONG") if a line exceeds MAX_LINE_BYTES.
        """
        self._buf.extend(data)
        results = []
        while True:
            idx = self._buf.find(b"\n")
            if idx == -1:
                # No complete line yet: too much data without a newline is an attack/bug.
                if len(self._buf) > MAX_LINE_BYTES:
                    self._buf.clear()
                    raise ProtocolError("LINE_TOO_LONG", "no newline within the size limit")
                break
            # Cut on bytes first, decode later: a multi-byte character split across
            # two recv() calls stays intact because we only decode whole lines.
            line = bytes(self._buf[:idx])
            del self._buf[:idx + 1]
            if len(line) > MAX_LINE_BYTES:
                self._buf.clear()
                raise ProtocolError("LINE_TOO_LONG", f"line is {len(line)} bytes")
            if not line.strip():
                continue  # skip empty lines
            try:
                results.append(decode_line(line))
            except ProtocolError as exc:
                if exc.code == "LINE_TOO_LONG":
                    raise
                results.append(exc)  # bad JSON: caller answers BAD_PACKET and continues
        return results


class PendingTracker:
    """Client-side list of messages waiting for an ACK."""

    def __init__(self, timeout=ACK_TIMEOUT_SEC, max_retries=MAX_RETRIES):
        """Set the ACK timeout and the retry limit; start with nothing pending."""
        self._timeout = timeout
        self._max_retries = max_retries
        self._lock = threading.Lock()
        # msg_id -> [pkt, first_sent, last_sent, retries]
        self._items = {}

    def add(self, pkt, now):
        """Start tracking a packet that has just been sent."""
        with self._lock:
            self._items[pkt["msg_id"]] = [pkt, now, now, 0]

    def ack(self, msg_id):
        """Remove msg_id; return True if it was pending."""
        with self._lock:
            return self._items.pop(msg_id, None) is not None

    def due_for_retry(self, now):
        """Return packets whose ACK timed out and that may be resent."""
        due = []
        with self._lock:
            for item in self._items.values():
                pkt, _first, last, retries = item
                if retries < self._max_retries and now - last >= self._timeout:
                    item[2] = now
                    item[3] = retries + 1
                    due.append(pkt)
        return due

    def expired(self, now):
        """Return and remove msg_ids that used up all retries."""
        with self._lock:
            gone = [
                msg_id for msg_id, (_pkt, _first, last, retries) in self._items.items()
                if retries >= self._max_retries and now - last >= self._timeout
            ]
            for msg_id in gone:
                del self._items[msg_id]
        return gone

    def all_pending(self):
        """Return all pending packets (resent after reconnecting)."""
        with self._lock:
            return [item[0] for item in self._items.values()]


class DuplicateFilter:
    """Server-side memory of the most recent message ids."""

    def __init__(self, maxlen=1000):
        """Remember at most maxlen ids; the oldest is forgotten first."""
        self._maxlen = maxlen
        self._lock = threading.Lock()
        self._ids = OrderedDict()

    def seen(self, msg_id):
        """Return True if msg_id was seen before; otherwise remember it and return False."""
        with self._lock:
            if msg_id in self._ids:
                return True
            self._ids[msg_id] = None
            if len(self._ids) > self._maxlen:
                self._ids.popitem(last=False)
            return False


def backoff_delay(attempt, rng=random):
    """Return the reconnect delay in seconds for this attempt (with ±20% jitter)."""
    index = max(0, min(attempt, len(BACKOFF_STEPS) - 1))
    base = BACKOFF_STEPS[index]
    return base * rng.uniform(1 - BACKOFF_JITTER, 1 + BACKOFF_JITTER)


class Heartbeat:
    """Tracks last send/receive times to decide when to PING and when a link is dead."""

    def __init__(self, ping_interval=PING_INTERVAL_SEC, timeout=IDLE_TIMEOUT_SEC):
        """Start both timers at the current time."""
        self._ping_interval = ping_interval
        self._timeout = timeout
        start = time.time()
        self._last_send = start
        self._last_recv = start

    def on_send(self, now):
        """Record that something was sent at `now`."""
        self._last_send = now

    def on_receive(self, now):
        """Record that something (including PONG) was received at `now`."""
        self._last_recv = now

    def needs_ping(self, now):
        """Return True if nothing was sent for ping_interval seconds."""
        return now - self._last_send >= self._ping_interval

    def is_dead(self, now):
        """Return True if nothing was received for timeout seconds."""
        return now - self._last_recv >= self._timeout
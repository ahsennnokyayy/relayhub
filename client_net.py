"""Client network engine (no Tkinter). Used by client.py and tools/stress_test.py.

Owner: Group 3 (Ece Sude Öztürk & Rana Kaplan)
Contract: PROTOKOL.md section 6.5 (event list), GOREVLER.md task 3B.
"""

import logging
import queue
import socket
import threading
import time

from protocol import (
    DEFAULT_ROLE, LOGIN_TIMEOUT_SEC, RECV_BUFSIZE, ROLE_CHANGED, ROLES,
    ProtocolError, encode_packet, make_packet, new_msg_id,
)
from reliability import Heartbeat, PacketBuffer, PendingTracker, backoff_delay, send_packet
from security import create_client_ssl_context

log = logging.getLogger(__name__)

CONNECT_TIMEOUT_SEC = 5   # TCP connect timeout (GOREVLER.md 3B)
POLL_SEC = 0.5            # recv() timeout; timers run at this granularity

_STOP = object()          # returned by _session when the thread must end for good
_RETRYABLE_LOGIN_CODES = {"SERVER_FULL", "TOO_MANY_FROM_IP", "LOGIN_TIMEOUT"}


class ClientConnection:
    """Connects, logs in, sends chat messages, and pushes events to event_queue."""

    def __init__(self, host, port, username, password, mode, event_queue,
                 use_tls=False, cafile=None):
        """Store settings; nothing is opened until start() is called."""
        self.rtt_log = []  # (msg_id, packet_bytes, rtt_ms) for performance tests
        self.retried_ids = set()  # msg_ids that were resent (their RTT is not logged)
        self.username = username
        self.role = DEFAULT_ROLE  # updated from LOGIN_OK / ROLE_CHANGED
        self._host = host
        self._port = port
        self._password = password
        self._mode = mode
        self._events = event_queue
        self._use_tls = use_tls
        self._cafile = cafile

        self._pending = PendingTracker()
        self._send_lock = threading.Lock()   # one writer at a time on the socket
        self._state_lock = threading.Lock()  # protects _sock and _sent_at
        self._sock = None
        self._hb = Heartbeat()
        self._sent_at = {}                   # msg_id -> (perf_counter at first send, bytes)
        self._stop = threading.Event()
        self._ever_logged_in = False
        self._session_logged_in = False
        self._thread = None

    # ------------------------------------------------------------------ public API

    def start(self):
        """Start the background network thread and return immediately."""
        self._thread = threading.Thread(target=self._run, name="client-net", daemon=True)
        self._thread.start()

    def send_chat(self, text, receiver=""):
        """Queue and send a chat message. Thread-safe. Return its msg_id."""
        msg_id = new_msg_id()
        pkt_type = "MSG_PRIVATE" if receiver else "MSG_BROADCAST"
        pkt = make_packet(pkt_type, sender=self.username, receiver=receiver,
                          payload=text, msg_id=msg_id)
        nbytes = len(encode_packet(pkt))  # raises ProtocolError if the line is too long
        with self._state_lock:
            self._sent_at[msg_id] = (time.perf_counter(), nbytes)
        self._pending.add(pkt, time.time())
        self._send(pkt)  # if not connected, it goes out after reconnecting
        return msg_id

    def request_history(self):
        """Ask the server for the recent history again."""
        self._send(make_packet("HISTORY"))

    def kick(self, username):
        """Ask the server to remove `username` (admin only; the server checks the role)."""
        self._send(make_packet("KICK", receiver=username))

    def set_role(self, username, role):
        """Ask the server to change the role of `username` (admin only).

        Raises ValueError if `role` is not one of protocol.ROLES.
        """
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r}, expected one of {ROLES}")
        self._send(make_packet("SET_ROLE", receiver=username, payload=role))

    def logout(self):
        """Send LOGOUT and stop without reconnecting."""
        self._send(make_packet("LOGOUT"))
        self._stop.set()
        self._close_socket()

    # ------------------------------------------------------------------ internals

    def _emit(self, *event):
        """Put one event tuple on the event queue."""
        self._events.put(event)

    def _send(self, pkt):
        """Send pkt if connected. Return True on success. Never raises OSError."""
        with self._state_lock:
            sock = self._sock
        if sock is None:
            return False
        try:
            send_packet(sock, pkt, self._send_lock)
        except OSError as exc:
            log.debug("send failed: %s", exc)
            return False
        self._hb.on_send(time.time())
        return True

    def _close_socket(self):
        """Close the current socket (if any) so a blocked recv() returns."""
        with self._state_lock:
            sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _connect(self):
        """Open the TCP (and TLS) connection and return the socket."""
        sock = socket.create_connection((self._host, self._port), timeout=CONNECT_TIMEOUT_SEC)
        try:
            # Small packets: do not let Nagle's algorithm inflate the measured RTT.
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if self._use_tls:
                sock = create_client_ssl_context(self._cafile).wrap_socket(sock)
            sock.settimeout(POLL_SEC)
        except OSError:
            sock.close()
            raise
        return sock

    def _run(self):
        """Network thread: connect, run a session, reconnect with backoff when it drops."""
        attempt = 0  # consecutive failed reconnects
        while not self._stop.is_set():
            self._session_logged_in = False
            try:
                sock = self._connect()
            except OSError as exc:
                if not self._ever_logged_in:
                    self._emit("login_fail", "CONNECT_FAILED", f"cannot connect: {exc}")
                    return
                result = f"connect failed: {exc}"
            else:
                result = self._session(sock)
            if result is _STOP or self._stop.is_set():
                return
            if self._session_logged_in:
                attempt = 0
                self._emit("disconnected", result)
            attempt += 1
            delay = backoff_delay(attempt - 1)
            self._emit("reconnecting", attempt, delay)
            self._wait(delay)

    def _wait(self, delay):
        """Sleep for delay seconds while still expiring undelivered messages."""
        end = time.time() + delay
        while not self._stop.is_set() and time.time() < end:
            self._tick(time.time(), online=False)
            self._stop.wait(POLL_SEC)

    def _tick(self, now, online):
        """Run timer work. Return a reason string if the link must be dropped."""
        for pkt in self._pending.due_for_retry(now):
            self.retried_ids.add(pkt["msg_id"])
            if online:
                self._send(pkt)
        for msg_id in self._pending.expired(now):
            with self._state_lock:
                self._sent_at.pop(msg_id, None)
            self._emit("not_delivered", msg_id)
        if online:
            if self._hb.is_dead(now):
                return "heartbeat timeout"
            if self._hb.needs_ping(now):
                self._send(make_packet("PING"))
        return None

    def _session(self, sock):
        """Run one connection. Return _STOP (end thread) or a reason string (reconnect)."""
        with self._state_lock:
            self._sock = sock
        self._hb = Heartbeat()
        buf = PacketBuffer()
        logged_in = False
        mode = "login" if self._ever_logged_in else self._mode
        login_pkt = make_packet("LOGIN", payload={
            "username": self.username, "password": self._password, "mode": mode})
        deadline = time.time() + LOGIN_TIMEOUT_SEC
        try:
            if not self._send(login_pkt):
                return "send failed"
            while not self._stop.is_set():
                try:
                    data = sock.recv(RECV_BUFSIZE)
                except socket.timeout:
                    data = None
                except OSError as exc:
                    return _STOP if self._stop.is_set() else f"connection error: {exc}"
                if data == b"":
                    return "server closed the connection"
                if data:
                    try:
                        items = buf.feed(data)
                    except ProtocolError as exc:
                        return f"protocol error: {exc.code}"
                    for item in items:
                        if isinstance(item, ProtocolError):
                            log.warning("bad line from server: %s", item)
                            continue
                        self._hb.on_receive(time.time())
                        outcome = self._handle(item, logged_in)
                        if outcome == "logged_in":
                            logged_in = True
                        elif outcome is not None:
                            return outcome
                now = time.time()
                if not logged_in:
                    if now > deadline:
                        if self._ever_logged_in:
                            return "login timeout"
                        self._emit("login_fail", "LOGIN_TIMEOUT", "server did not answer")
                        return _STOP
                    continue
                reason = self._tick(now, online=True)
                if reason:
                    return reason
            return _STOP
        finally:
            self._close_socket()

    def _handle(self, pkt, logged_in):
        """Turn one server packet into events.

        Return None to continue, "logged_in" after a successful login,
        _STOP to end the thread, or a reason string to reconnect.
        """
        ptype = pkt.get("type")
        payload = pkt.get("payload")
        if ptype == "STATUS" and isinstance(payload, dict):
            code = payload.get("code", "")
            text = payload.get("text", "")
            if code == "LOGIN_OK" and not logged_in:
                return self._on_login_ok(payload)
            if code == "KICKED":
                self._emit("status", "KICKED", text)
                self._stop.set()
                return _STOP
            if not logged_in:
                if self._ever_logged_in and code in _RETRYABLE_LOGIN_CODES:
                    return code
                self._emit("login_fail", code, text)
                return _STOP
            if code == "USER_LIST":
                self._emit("users", payload.get("users", []))
            elif code == "JOIN":
                self._emit("join", text)
            elif code == "LEAVE":
                self._emit("leave", text)
            elif code == ROLE_CHANGED and text in ROLES:
                self._update_role(text)
            else:
                self._emit("status", code, text)
        elif ptype == "ACK":
            self._on_ack(pkt.get("msg_id", ""))
        elif ptype == "HISTORY" and logged_in:
            self._emit("history", payload)
        elif ptype in ("MSG_BROADCAST", "MSG_PRIVATE") and logged_in:
            self._emit("message", pkt)
        return None  # PONG and anything unknown only refresh the heartbeat

    def _on_login_ok(self, payload):
        """Announce the login (or reconnect) and resend unacknowledged messages."""
        if self._ever_logged_in:
            self._emit("reconnected")
            # The user list may have changed while we were offline: refresh it.
            self._emit("users", payload.get("users", []))
        else:
            self._emit("login_ok", payload.get("users", []))
        # LOGIN_OK carries the role in `text` (PROTOKOL.md 3.4); fall back to the default.
        text = payload.get("text", "")
        self._update_role(text if text in ROLES else DEFAULT_ROLE)
        self._ever_logged_in = True
        self._session_logged_in = True
        for pkt in self._pending.all_pending():
            self.retried_ids.add(pkt["msg_id"])
            self._send(pkt)
        return "logged_in"

    def _update_role(self, role):
        """Remember the role and tell the GUI."""
        self.role = role
        self._emit("role", role)

    def _on_ack(self, msg_id):
        """Handle an ACK: stop tracking the message and record its RTT."""
        if not self._pending.ack(msg_id):
            return  # duplicate or late ACK
        with self._state_lock:
            sent = self._sent_at.pop(msg_id, None)
        if sent is not None and msg_id not in self.retried_ids:
            t0, nbytes = sent
            self.rtt_log.append((msg_id, nbytes, (time.perf_counter() - t0) * 1000.0))
        self._emit("ack", msg_id)
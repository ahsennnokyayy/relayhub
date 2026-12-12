"""Multithreaded TCP chat server: listener, one worker per client, single dispatcher.

Owner: Group 4 (Elif Dalmış & Zeynep Erva Depeler)
Contract: PROTOKOL.md sections 3-4, GOREVLER.md tasks 4A-4D, Phase 1 report section 3.2.1.

Usage:
    python server.py --host 0.0.0.0 --port 5000 --db chat.db [--admin USERNAME] [--tls --cert cert.pem --key key.pem] [--test-mode]
"""

import argparse
import logging
import queue
import socket
import ssl
import threading
import time

from database import Database
from protocol import (
    DEFAULT_PORT,
    DEFAULT_ROLE,
    FORBIDDEN,
    HISTORY_LIMIT,
    IDLE_TIMEOUT_SEC,
    LOGIN_TIMEOUT_SEC,
    MAX_CLIENTS,
    MAX_PER_IP,
    MAX_TEXT_CHARS,
    PING_INTERVAL_SEC,
    RECV_BUFSIZE,
    ROLE_CHANGED,
    ROLES,
    SERVER_NAME,
    ProtocolError,
    history_packets,
    make_packet,
    now_hhmmss,
    status_packet,
)
from reliability import DuplicateFilter, Heartbeat, PacketBuffer, send_packet
from security import (
    RateLimiter,
    check_login,
    check_permission,
    create_server_ssl_context,
    hash_password,
    sanitize_text,
    validate_packet,
    validate_password,
    validate_username,
)

log = logging.getLogger("server")

_POLL_TIMEOUT_SEC = 1.0
_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"


def configure_logging(log_level="INFO", log_file="server.log"):
    """Configure logging to write timestamped events to both console and server.log."""
    numeric_level = getattr(logging, str(log_level).upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    # Clear existing handlers so repeated calls in tests do not duplicate log lines.
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_LOG_DATEFMT)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)


def detect_local_ip():
    """Detect the server's LAN IPv4 address using a UDP socket probe (no packets sent)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


class ClientSession:
    """State of one TCP client connection."""

    def __init__(self, sock, addr):
        """Initialize per-connection locks, heartbeat, rate limiter, and metadata."""
        self.sock = sock
        self.addr = addr
        self.username = None
        self.send_lock = threading.Lock()
        self.heartbeat = Heartbeat(PING_INTERVAL_SEC, IDLE_TIMEOUT_SEC)
        self.rate_limiter = RateLimiter()
        self.alive = True
        self.connected_at = time.monotonic()


class ChatServer:
    """Owns shared state (sessions, clients_lock, message_queue) and server threads."""

    def __init__(
        self,
        host,
        port,
        db,
        ssl_context=None,
        test_mode=False,
        tls=False,
        cert=None,
        key=None,
        admin_user=None,
    ):
        """Initialize server configuration, shared session state, and message queue."""
        self.host = host
        self.port = port
        self.bound_port = port
        self.db = db
        self.test_mode = test_mode
        self.admin_user = admin_user

        if ssl_context is not None:
            self.ssl_ctx = ssl_context
        elif tls:
            self.ssl_ctx = create_server_ssl_context(cert, key)
        else:
            self.ssl_ctx = None
        # Alias kept for compatibility with the original stub signature.
        self.ssl_context = self.ssl_ctx

        self.clients_lock = threading.Lock()
        self._auth_lock = threading.Lock()
        self.sessions = {}       # dict[str, ClientSession]: authenticated online users
        self.all_sessions = set()  # set[ClientSession]: all connected sockets
        self.ip_counts = {}      # dict[str, int]: active connections per client IP

        self.message_queue = queue.Queue()
        self.duplicate_filter = DuplicateFilter()

        self._listen_sock = None
        self._running = False
        self._stopped = False
        self._stop_lock = threading.Lock()
        self._ready_event = threading.Event()
        self._dispatcher_thread = None
        self._worker_threads = set()
        self._threads_lock = threading.Lock()
        self._promote_startup_admin()

    def _promote_startup_admin(self):
        """Promote the configured --admin user if they already exist in the database."""
        if not self.admin_user or self.db is None:
            return
        if self.db.set_role(self.admin_user, "admin"):
            log.info("Promoted user=%s to admin on startup", self.admin_user)
        else:
            log.info(
                "Admin target user=%s not registered yet; will promote upon registration",
                self.admin_user,
            )

    def start_listening(self):
        """Bind and listen on the TCP socket, exposing bound_port (useful for port=0 tests)."""
        if self._listen_sock is not None:
            return
        listen_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listen_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listen_sock.bind((self.host, self.port))
        listen_sock.listen(MAX_CLIENTS)
        listen_sock.settimeout(_POLL_TIMEOUT_SEC)

        self._listen_sock = listen_sock
        self.bound_port = listen_sock.getsockname()[1]
        self._running = True
        self._stopped = False
        self._ready_event.set()

        local_ip = detect_local_ip()
        log.info(
            "Server listening on %s:%d (LAN IP: %s, tls=%s, test_mode=%s)",
            self.host,
            self.bound_port,
            local_ip,
            self.ssl_ctx is not None,
            self.test_mode,
        )

    def wait_until_ready(self, timeout=5.0):
        """Block until the listening socket is bound and return the bound port."""
        if not self._ready_event.wait(timeout=timeout):
            raise TimeoutError("Server did not become ready in time")
        return self.bound_port

    def serve_forever(self):
        """Start the dispatcher thread and run the TCP accept loop until stopped."""
        self.start_listening()

        self._dispatcher_thread = threading.Thread(
            target=self.dispatcher_loop,
            name="DispatcherThread",
            daemon=True,
        )
        self._dispatcher_thread.start()

        while self._running:
            try:
                conn, addr = self._listen_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            client_ip = addr[0]
            reject_pkt = None
            session = None

            with self.clients_lock:
                if len(self.all_sessions) >= MAX_CLIENTS:
                    reject_pkt = status_packet("SERVER_FULL", "Server is full")
                elif not self.test_mode and self.ip_counts.get(client_ip, 0) >= MAX_PER_IP:
                    reject_pkt = status_packet(
                        "TOO_MANY_FROM_IP", "Too many connections from this IP"
                    )
                else:
                    session = ClientSession(conn, addr)
                    self.all_sessions.add(session)
                    self.ip_counts[client_ip] = self.ip_counts.get(client_ip, 0) + 1

            if reject_pkt is not None:
                log.warning("Rejected connection from %s: %s", addr, reject_pkt["payload"]["code"])
                try:
                    send_packet(conn, reject_pkt)
                except OSError:
                    pass
                self._close_socket(conn)
                continue

            log.info("Accepted connection from %s", addr)
            # Do NOT call wrap_socket() here; TLS handshake runs inside worker_loop.
            worker_thread = threading.Thread(
                target=self._run_worker,
                args=(session,),
                daemon=True,
            )
            with self._threads_lock:
                self._worker_threads.add(worker_thread)
            worker_thread.start()

    def _run_worker(self, session):
        """Execute worker_loop and untrack the thread on exit."""
        try:
            self.worker_loop(session)
        finally:
            with self._threads_lock:
                self._worker_threads.discard(threading.current_thread())

    def stop(self):
        """Gracefully stop the accept loop, close all active sessions, and close the DB."""
        with self._stop_lock:
            if self._stopped:
                return
            self._stopped = True
            self._running = False

        if self._listen_sock is not None:
            self._close_socket(self._listen_sock)
            self._listen_sock = None

        self.message_queue.put(None)

        with self.clients_lock:
            active_sessions = list(self.all_sessions)

        for session in active_sessions:
            session.alive = False
            self._close_socket(session.sock)

        if self._dispatcher_thread is not None and self._dispatcher_thread.is_alive():
            self._dispatcher_thread.join(timeout=_POLL_TIMEOUT_SEC)

        with self._threads_lock:
            workers = list(self._worker_threads)
        for worker_thread in workers:
            if worker_thread is not threading.current_thread() and worker_thread.is_alive():
                worker_thread.join(timeout=_POLL_TIMEOUT_SEC)

        if self.db is not None:
            self.db.close()

        log.info("Server stopped")

    def _close_socket(self, sock):
        """Safely shut down and close a socket, ignoring OSError."""
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def safe_send(self, session, pkt):
        """Send pkt under session.send_lock; mark dead and close socket on OSError."""
        if not session.alive:
            return False
        try:
            send_packet(session.sock, pkt, session.send_lock)
            session.heartbeat.on_send(time.time())
            return True
        except OSError as exc:
            log.debug("Send failed for addr=%s user=%s: %s", session.addr, session.username, exc)
            session.alive = False
            self._close_socket(session.sock)
            return False
        except ProtocolError as exc:
            log.error("Failed to encode packet for user=%s: %s", session.username, exc)
            return False

    def broadcast(self, pkt, exclude=None):
        """Send pkt to every authenticated session except `exclude` without holding clients_lock."""
        with self.clients_lock:
            targets = [s for u, s in self.sessions.items() if u != exclude]
        for session in targets:
            self.safe_send(session, pkt)

    def authenticate_session(self, session, username):
        """Kick any duplicate session, send LOGIN_OK, then register in self.sessions.

        LOGIN_OK is sent before adding the session to self.sessions so concurrent
        broadcasts cannot arrive before LOGIN_OK. Returns the list of online
        usernames, or None if sending LOGIN_OK failed.
        """
        with self._auth_lock:
            with self.clients_lock:
                old_session = self.sessions.pop(username, None)
                online_users = list(self.sessions.keys())
                if username not in online_users:
                    online_users.append(username)

            if old_session is not None and old_session is not session:
                log.info(
                    "Kicking previous session for user=%s old_addr=%s new_addr=%s",
                    username,
                    old_session.addr,
                    session.addr,
                )
                self.safe_send(
                    old_session,
                    status_packet("KICKED", "Logged in from another location"),
                )
                old_session.alive = False
                self._close_socket(old_session.sock)

            role = (
                (self.db.get_role(username) or DEFAULT_ROLE)
                if self.db is not None
                else DEFAULT_ROLE
            )
            if not self.safe_send(
                session,
                status_packet("LOGIN_OK", role, users=online_users),
            ):
                return None

            with self.clients_lock:
                session.username = username
                self.sessions[username] = session
                online_users = list(self.sessions.keys())

        return online_users

    def cleanup_session(self, session):
        """Remove a disconnected session under clients_lock and notify others if needed."""
        client_ip = session.addr[0]
        was_active_user = False
        online_users = []

        with self.clients_lock:
            self.all_sessions.discard(session)
            if client_ip in self.ip_counts:
                self.ip_counts[client_ip] -= 1
                if self.ip_counts[client_ip] <= 0:
                    del self.ip_counts[client_ip]

            # Guard against removing a newer session that replaced a KICKED one.
            if session.username is not None and self.sessions.get(session.username) is session:
                del self.sessions[session.username]
                was_active_user = True
                online_users = list(self.sessions.keys())

        session.alive = False
        self._close_socket(session.sock)

        duration = time.monotonic() - session.connected_at
        log.info(
            "Disconnected user=%s addr=%s duration=%.2fs",
            session.username,
            session.addr,
            duration,
        )

        if was_active_user and self._running:
            self.broadcast(status_packet("LEAVE", session.username), exclude=session.username)
            self.broadcast(
                status_packet("USER_LIST", users=online_users),
                exclude=session.username,
            )

    def _perform_tls_handshake(self, session):
        """Integration hook (G4-B): perform TLS handshake inside the client's worker thread."""
        if self.ssl_ctx is None:
            return True
        try:
            session.sock.settimeout(LOGIN_TIMEOUT_SEC)
            session.sock = self.ssl_ctx.wrap_socket(session.sock, server_side=True)
            return True
        except (socket.timeout, ssl.SSLError, OSError) as exc:
            log.warning("TLS handshake failed for addr=%s: %s", session.addr, exc)
            session.alive = False
            self._close_socket(session.sock)
            return False

    def _send_history(self, session):
        """Fetch recent history for session.username and send HISTORY packet(s)."""
        if session.username is None or not session.alive:
            return False
        messages = self.db.get_recent_history(session.username, limit=HISTORY_LIMIT)
        try:
            packets = history_packets(messages)
        except ProtocolError as exc:
            log.error("Failed to build HISTORY packets for user=%s: %s", session.username, exc)
            return True
        for hist_pkt in packets:
            if not self.safe_send(session, hist_pkt):
                return False
        return True

    def _send_login_history(self, session):
        """Send recent HISTORY packet(s) right after LOGIN_OK."""
        return self._send_history(session)

    def _handle_login(self, session, pkt):
        """Authenticate or register a client from a LOGIN packet and handle KICKED eviction."""
        if session.username is not None:
            self.safe_send(session, status_packet("BAD_PACKET", "Already logged in"))
            return True

        payload = pkt.get("payload")
        if not isinstance(payload, dict):
            self.safe_send(session, status_packet("BAD_PACKET", "Invalid LOGIN payload"))
            return True

        username = payload.get("username")
        password = payload.get("password")
        mode = payload.get("mode")

        if mode == "register":
            if not validate_username(username) or not validate_password(password):
                self.safe_send(
                    session, status_packet("INVALID_INPUT", "Invalid username or password format")
                )
                return True
            salt, pw_hash = hash_password(password)
            if not self.db.register_user(username, salt, pw_hash):
                self.safe_send(
                    session, status_packet("USER_EXISTS", "Username is already taken")
                )
                return True
            if self.admin_user and username == self.admin_user:
                self.db.set_role(username, "admin")
                log.info("Promoted newly registered user=%s to admin", username)
        elif mode == "login":
            result = check_login(self.db, username, password)
            if result == "LOCKED":
                self.safe_send(
                    session, status_packet("LOCKED", "Account temporarily locked")
                )
                return True
            if result != "OK":
                self.safe_send(
                    session, status_packet("LOGIN_FAIL", "Invalid username or password")
                )
                return True
        else:
            self.safe_send(session, status_packet("BAD_PACKET", "Invalid login mode"))
            return True

        online_users = self.authenticate_session(session, username)
        if online_users is None:
            return False
        log.info("User logged in: user=%s addr=%s mode=%s", username, session.addr, mode)

        if not self._send_login_history(session):
            return False
        self.broadcast(status_packet("JOIN", username), exclude=username)
        self.broadcast(status_packet("USER_LIST", users=online_users), exclude=username)
        return True

    def handle_chat_packet(self, session, pkt, sender_role=None):
        """Check permission, rate-limit, sanitize, validate receiver, and enqueue chat packet."""
        if session.username is None:
            self.safe_send(session, status_packet("NOT_AUTH", "Not authenticated"))
            return True

        role = sender_role if sender_role is not None else self.db.get_role(session.username)
        if not check_permission(role, pkt.get("type")):
            self.safe_send(session, status_packet(FORBIDDEN, "Permission denied"))
            return True

        if not self.test_mode and not session.rate_limiter.allow():
            log.warning("Rate limit exceeded for user=%s addr=%s", session.username, session.addr)
            self.safe_send(session, status_packet("RATE_LIMIT", "Rate limit exceeded"))
            return True

        clean_text = sanitize_text(pkt.get("payload", ""))
        if not 1 <= len(clean_text) <= MAX_TEXT_CHARS:
            self.safe_send(session, status_packet("BAD_PACKET", "Invalid message length"))
            return True

        pkt_type = pkt.get("type")
        receiver = pkt.get("receiver", "")
        if pkt_type == "MSG_PRIVATE":
            if not receiver or not self.db.user_exists(receiver):
                self.safe_send(
                    session,
                    status_packet("UNKNOWN_USER", f"Unknown user: {receiver}"),
                )
                return True
        elif pkt_type == "MSG_BROADCAST":
            receiver = ""
        else:
            self.safe_send(session, status_packet("BAD_PACKET", "Unsupported chat packet type"))
            return True

        msg_id = pkt.get("msg_id", "")
        if not msg_id:
            self.safe_send(session, status_packet("BAD_PACKET", "Missing msg_id"))
            return True

        # Enforce server-authoritative sender and timestamp (S6).
        clean_pkt = make_packet(
            pkt_type,
            sender=session.username,
            receiver=receiver,
            payload=clean_text,
            msg_id=msg_id,
            timestamp=now_hhmmss(),
        )
        self.message_queue.put((session, clean_pkt, time.time()))
        return True

    def handle_history_request(self, session, pkt=None):
        """Respond to an explicit HISTORY request from an authenticated client."""
        _ = pkt
        log.debug("Serving HISTORY request for user=%s", session.username)
        return self._send_history(session)

    def handle_kick_packet(self, session, pkt, sender_role=None):
        """Verify admin permission/target rules and kick an online non-admin user."""
        if session.username is None:
            self.safe_send(session, status_packet("NOT_AUTH", "Not authenticated"))
            return True

        role = sender_role if sender_role is not None else self.db.get_role(session.username)
        if not check_permission(role, "KICK"):
            self.safe_send(session, status_packet(FORBIDDEN, "Permission denied"))
            return True

        receiver = pkt.get("receiver", "")
        if receiver == session.username:
            self.safe_send(session, status_packet(FORBIDDEN, "Cannot kick yourself"))
            return True

        target_role = self.db.get_role(receiver)
        if target_role is None:
            self.safe_send(session, status_packet("UNKNOWN_USER", f"Unknown user: {receiver}"))
            return True
        if target_role == "admin":
            self.safe_send(session, status_packet(FORBIDDEN, "Cannot kick an admin"))
            return True

        reason = sanitize_text(pkt.get("payload", ""))
        kick_text = reason or "Kicked by admin"

        with self.clients_lock:
            target_session = self.sessions.pop(receiver, None)
            online_users = list(self.sessions.keys())

        if target_session is not None:
            log.info(
                "Admin user=%s kicked target=%s reason=%r",
                session.username,
                receiver,
                kick_text,
            )
            self.safe_send(target_session, status_packet("KICKED", kick_text))
            target_session.alive = False
            self._close_socket(target_session.sock)
            self.broadcast(status_packet("LEAVE", receiver), exclude=receiver)
            self.broadcast(status_packet("USER_LIST", users=online_users), exclude=receiver)

        return True

    def handle_set_role_packet(self, session, pkt, sender_role=None):
        """Verify admin permission, update target role in DB, and notify online target."""
        if session.username is None:
            self.safe_send(session, status_packet("NOT_AUTH", "Not authenticated"))
            return True

        role = sender_role if sender_role is not None else self.db.get_role(session.username)
        if not check_permission(role, "SET_ROLE"):
            self.safe_send(session, status_packet(FORBIDDEN, "Permission denied"))
            return True

        receiver = pkt.get("receiver", "")
        new_role = pkt.get("payload", "")
        if new_role not in ROLES:
            self.safe_send(session, status_packet("BAD_PACKET", f"Invalid role: {new_role}"))
            return True

        if not self.db.set_role(receiver, new_role):
            self.safe_send(session, status_packet("UNKNOWN_USER", f"Unknown user: {receiver}"))
            return True

        log.info(
            "Admin user=%s changed role of user=%s to %s",
            session.username,
            receiver,
            new_role,
        )
        with self.clients_lock:
            target_session = self.sessions.get(receiver)
        if target_session is not None:
            self.safe_send(target_session, status_packet(ROLE_CHANGED, new_role))

        return True

    def handle_packet(self, session, pkt):
        """Validate and dispatch one decoded packet from a client worker thread.

        Integration hook (G4-B): extend or customize per-packet handling here.
        """
        ok, err_code = validate_packet(pkt, session.username is not None)
        if not ok:
            self.safe_send(session, status_packet(err_code, "Invalid packet"))
            return True

        pkt_type = pkt.get("type")
        if pkt_type == "LOGIN":
            return self._handle_login(session, pkt)

        sender_role = None
        if session.username is not None:
            sender_role = self.db.get_role(session.username)
            if not check_permission(sender_role, pkt_type):
                log.warning(
                    "Permission denied for user=%s role=%s action=%s",
                    session.username,
                    sender_role,
                    pkt_type,
                )
                self.safe_send(session, status_packet(FORBIDDEN, "Permission denied"))
                return True

        if pkt_type == "PING":
            self.safe_send(session, make_packet("PONG", sender=SERVER_NAME))
            return True
        if pkt_type == "LOGOUT":
            log.info("User logged out: user=%s addr=%s", session.username, session.addr)
            return False
        if pkt_type in ("MSG_BROADCAST", "MSG_PRIVATE"):
            return self.handle_chat_packet(session, pkt, sender_role=sender_role)
        if pkt_type == "HISTORY":
            return self.handle_history_request(session)
        if pkt_type == "KICK":
            return self.handle_kick_packet(session, pkt, sender_role=sender_role)
        if pkt_type == "SET_ROLE":
            return self.handle_set_role_packet(session, pkt, sender_role=sender_role)

        self.safe_send(session, status_packet("BAD_PACKET", "Unsupported packet type"))
        return True

    def _check_login_timeout(self, session):
        """Send LOGIN_TIMEOUT and close the session if unauthenticated time exceeded."""
        if session.username is not None:
            return False
        elapsed = time.monotonic() - session.connected_at
        if elapsed > LOGIN_TIMEOUT_SEC:
            log.info("Login timeout for addr=%s after %.2fs", session.addr, elapsed)
            self.safe_send(session, status_packet("LOGIN_TIMEOUT", "Login timed out"))
            session.alive = False
            self._close_socket(session.sock)
            return True
        return False

    def worker_loop(self, session):
        """Per-client worker thread: TLS handshake, framed reads, timeouts, and cleanup.

        Integration hook (G4-B): plugs in full packet handling and HISTORY logic.
        """
        try:
            if not self._perform_tls_handshake(session):
                return

            session.sock.settimeout(_POLL_TIMEOUT_SEC)
            buf = PacketBuffer()

            while self._running and session.alive:
                if self._check_login_timeout(session):
                    break

                try:
                    data = session.sock.recv(RECV_BUFSIZE)
                except socket.timeout:
                    if self._check_login_timeout(session):
                        break
                    if session.heartbeat.is_dead(time.time()):
                        log.info(
                            "Idle timeout for user=%s addr=%s after %.2fs",
                            session.username,
                            session.addr,
                            time.monotonic() - session.connected_at,
                        )
                        break
                    continue
                except OSError:
                    break

                if not data:
                    break

                if self._check_login_timeout(session):
                    break

                session.heartbeat.on_receive(time.time())

                try:
                    items = buf.feed(data)
                except ProtocolError as exc:
                    log.warning(
                        "Closing connection due to protocol error (%s) for addr=%s user=%s",
                        exc.code,
                        session.addr,
                        session.username,
                    )
                    break

                for item in items:
                    if self._check_login_timeout(session):
                        return
                    if isinstance(item, ProtocolError):
                        self.safe_send(session, status_packet("BAD_PACKET", str(item)))
                        continue
                    if not self.handle_packet(session, item):
                        return
        finally:
            self.cleanup_session(session)

    # Alias matching the original stub signature.
    worker = worker_loop

    def process_queued_message(self, session, pkt, created_at):
        """Persist message before broadcasting, send ACK to sender, and route to recipients."""
        msg_id = pkt.get("msg_id", "")
        sender = pkt.get("sender", "")
        receiver = pkt.get("receiver", "")
        timestamp = pkt.get("timestamp", "")
        payload = pkt.get("payload", "")
        pkt_type = pkt.get("type", "")
        ack_pkt = make_packet("ACK", sender=SERVER_NAME, msg_id=msg_id)

        # Persist to SQLite first so a storage error never marks msg_id as seen.
        saved = self.db.save_message(msg_id, sender, receiver, timestamp, payload, created_at)
        already_seen = self.duplicate_filter.seen(msg_id)
        if not saved or already_seen:
            log.debug(
                "Duplicate msg_id=%s from user=%s (saved=%s seen=%s)",
                msg_id,
                sender,
                saved,
                already_seen,
            )
            if session is not None and session.alive:
                self.safe_send(session, ack_pkt)
            return

        # Store-before-broadcast: SQLite commit completed; ACK sender then deliver.
        if session is not None and session.alive:
            self.safe_send(session, ack_pkt)

        if pkt_type == "MSG_BROADCAST":
            self.broadcast(pkt, exclude=sender)
        elif pkt_type == "MSG_PRIVATE":
            with self.clients_lock:
                target_session = self.sessions.get(receiver)
            if target_session is not None and receiver != sender:
                self.safe_send(target_session, pkt)
        else:
            log.warning("Dispatcher received unexpected packet type=%s", pkt_type)

    def dispatcher_loop(self):
        """Single dispatcher thread consuming message_queue in strict FIFO order.

        Enforces store-before-broadcast ordering and exits cleanly on None sentinel.
        """
        while self._running:
            try:
                item = self.message_queue.get(timeout=_POLL_TIMEOUT_SEC)
            except queue.Empty:
                continue

            try:
                if item is None:
                    break
                session, pkt, created_at = item
                self.process_queued_message(session, pkt, created_at)
            except Exception as exc:
                log.exception("Dispatcher error while processing message: %s", exc)
            finally:
                self.message_queue.task_done()

    # Alias matching the original stub signature.
    dispatcher = dispatcher_loop


def build_arg_parser():
    """Create the CLI argument parser for the RelayHub server."""
    parser = argparse.ArgumentParser(description="RelayHub chat server")
    parser.add_argument("--host", default="0.0.0.0", help="Host interface to bind")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="TCP listen port")
    parser.add_argument("--db", default="chat.db", help="Path to SQLite database file")
    parser.add_argument("--tls", action="store_true", help="Enable TLS 1.3 encryption")
    parser.add_argument("--cert", default=None, help="Path to TLS certificate PEM file")
    parser.add_argument("--key", default=None, help="Path to TLS private key PEM file")
    parser.add_argument(
        "--test-mode",
        action="store_true",
        help="Disable per-IP and rate limits (stress tests only)",
    )
    parser.add_argument(
        "--admin",
        default=None,
        help="Username to promote to admin on startup or upon registration",
    )
    parser.add_argument("--log-level", default="INFO", help="Logging verbosity level")
    return parser


def main(argv=None):
    """Parse CLI arguments, initialize database/TLS/logging, and run the server."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.tls and (not args.cert or not args.key):
        parser.error("--tls requires both --cert and --key")

    configure_logging(args.log_level)

    db = Database(args.db)
    db.init_db()

    server = ChatServer(
        host=args.host,
        port=args.port,
        db=db,
        test_mode=args.test_mode,
        tls=args.tls,
        cert=args.cert,
        key=args.key,
        admin_user=args.admin,
    )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("KeyboardInterrupt received; shutting down server...")
    finally:
        server.stop()


if __name__ == "__main__":
    main()

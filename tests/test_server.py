"""Unit tests for server.py.

Owner: Group 4 (Elif Dalmış & Zeynep Erva Depeler)
Contract: GOREVLER.md tasks 4A-4D.
Run all tests from the repository root: python -m unittest discover tests -v
"""

import contextlib
import os
import socket
import sqlite3
import sys
import threading
import time
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from database import Database
from protocol import (
    IDLE_TIMEOUT_SEC,
    MAX_PER_IP,
    MAX_TEXT_CHARS,
    PING_INTERVAL_SEC,
    RATE_LIMIT_PER_SEC,
    RECV_BUFSIZE,
    decode_line,
    encode_packet,
    make_packet,
    new_msg_id,
)
from reliability import DuplicateFilter, Heartbeat, PacketBuffer, send_packet
from security import RateLimiter, sanitize_text, validate_packet
from server import ChatServer


class _ProbeSocket:
    """No-op socket double used only to check if send_packet is implemented."""

    def sendall(self, data):
        return None


def _require_peer_modules():
    """Skip the test cleanly if required peer module functions are still stubs."""
    try:
        DuplicateFilter()
        Heartbeat(PING_INTERVAL_SEC, IDLE_TIMEOUT_SEC)
        PacketBuffer()
        send_packet(_ProbeSocket(), make_packet("PING"))
        RateLimiter()
        sanitize_text("probe")
        validate_packet(make_packet("PING"), False)
    except NotImplementedError as exc:
        raise unittest.SkipTest("Peer module not implemented yet") from exc


def _recv_packet(sock, buf, timeout=3.0):
    """Read one newline-delimited JSON packet from a TCP socket, or return None on EOF."""
    sock.settimeout(timeout)
    while b"\n" not in buf:
        chunk = sock.recv(RECV_BUFSIZE)
        if not chunk:
            return None
        buf.extend(chunk)
    idx = buf.index(b"\n")
    line = bytes(buf[:idx])
    del buf[: idx + 1]
    return decode_line(line)


def _send_json(sock, pkt):
    """Encode and send a single packet over a raw client socket."""
    sock.sendall(encode_packet(pkt))


def _assert_socket_closed(test_case, sock, buf, timeout=2.0):
    """Assert that the peer closed the TCP socket (EOF or connection reset)."""
    sock.settimeout(timeout)
    if b"\n" in buf:
        test_case.fail(f"Expected closed socket, but buffered data remains: {bytes(buf)!r}")
    try:
        trailing = sock.recv(RECV_BUFSIZE)
        test_case.assertEqual(trailing, b"", "Expected EOF after server closed socket")
    except (ConnectionResetError, ConnectionAbortedError, OSError):
        pass


class TestServer(unittest.TestCase):
    """Integration tests for ChatServer session management, limits, and shutdown."""

    def setUp(self):
        _require_peer_modules()

    @contextlib.contextmanager
    def _skip_if_peer_unimplemented(self):
        """Translate peer-module NotImplementedError stubs into unittest.SkipTest."""
        try:
            yield
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc

    def _start_server(self, test_mode=True):
        """Start ChatServer on 127.0.0.1 with an ephemeral port (port=0)."""
        db = Database(":memory:")
        db.init_db()
        try:
            with self._skip_if_peer_unimplemented():
                srv = ChatServer("127.0.0.1", 0, db, test_mode=test_mode)
        except Exception:
            db.close()
            raise
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        port = srv.wait_until_ready(timeout=5.0)
        return srv, thread, port

    def _login_client(self, port, username, password="secret123", mode="register"):
        """Connect, send LOGIN, and assert LOGIN_OK followed by initial HISTORY."""
        sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        buf = bytearray()
        _send_json(
            sock,
            make_packet(
                "LOGIN",
                payload={"username": username, "password": password, "mode": mode},
            ),
        )
        login_pkt = _recv_packet(sock, buf)
        self.assertIsNotNone(login_pkt)
        self.assertEqual(login_pkt["type"], "STATUS")
        self.assertEqual(login_pkt["payload"]["code"], "LOGIN_OK")
        self.assertIn(username, login_pkt["payload"]["users"])

        hist_pkt = _recv_packet(sock, buf)
        self.assertIsNotNone(hist_pkt)
        self.assertEqual(hist_pkt["type"], "HISTORY")
        return sock, buf, login_pkt, hist_pkt

    def test_kicked_on_duplicate_login(self):
        """Second login for an online user sends STATUS KICKED to first and keeps second active."""
        srv, thread, port = self._start_server(test_mode=True)
        sock1 = None
        sock2 = None
        buf1 = bytearray()
        buf2 = bytearray()

        try:
            with self._skip_if_peer_unimplemented():
                # First client registers and logs in as "ali" (receives LOGIN_OK then HISTORY).
                sock1, buf1, _, _ = self._login_client(port, "ali", mode="register")

                # Second client logs in with the same username "ali".
                sock2 = socket.create_connection(("127.0.0.1", port), timeout=3.0)
                _send_json(
                    sock2,
                    make_packet(
                        "LOGIN",
                        payload={"username": "ali", "password": "secret123", "mode": "login"},
                    ),
                )

                # First client must receive STATUS KICKED and have its socket closed.
                kicked_pkt = _recv_packet(sock1, buf1)
                self.assertIsNotNone(kicked_pkt)
                self.assertEqual(kicked_pkt["type"], "STATUS")
                self.assertEqual(kicked_pkt["payload"]["code"], "KICKED")
                _assert_socket_closed(self, sock1, buf1)

                # Second client must receive LOGIN_OK, then HISTORY, and remain active.
                pkt2 = _recv_packet(sock2, buf2)
                self.assertIsNotNone(pkt2)
                self.assertEqual(pkt2["type"], "STATUS")
                self.assertEqual(pkt2["payload"]["code"], "LOGIN_OK")
                self.assertIn("ali", pkt2["payload"]["users"])

                hist2 = _recv_packet(sock2, buf2)
                self.assertIsNotNone(hist2)
                self.assertEqual(hist2["type"], "HISTORY")

                _send_json(sock2, make_packet("PING"))
                pong_pkt = _recv_packet(sock2, buf2)
                self.assertIsNotNone(pong_pkt)
                self.assertEqual(pong_pkt["type"], "PONG")
        finally:
            for s in (sock1, sock2):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_broadcast_excludes_sender(self):
        """broadcast() sends to all authenticated sessions except the excluded username."""
        srv, thread, port = self._start_server(test_mode=True)
        sock_ali = None
        sock_ayse = None
        buf_ali = bytearray()
        buf_ayse = bytearray()

        try:
            with self._skip_if_peer_unimplemented():
                sock_ali, buf_ali, _, _ = self._login_client(port, "ali", mode="register")
                sock_ayse, buf_ayse, _, _ = self._login_client(port, "ayse", mode="register")

                # Drain JOIN and USER_LIST notifications sent to "ali" when "ayse" joined.
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "JOIN")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "USER_LIST")

                srv.broadcast(
                    make_packet("MSG_BROADCAST", sender="ali", payload="Merhaba", msg_id="a" * 32),
                    exclude="ali",
                )

                msg_for_ayse = _recv_packet(sock_ayse, buf_ayse)
                self.assertIsNotNone(msg_for_ayse)
                self.assertEqual(msg_for_ayse["type"], "MSG_BROADCAST")
                self.assertEqual(msg_for_ayse["payload"], "Merhaba")

                with self.assertRaises(socket.timeout):
                    _recv_packet(sock_ali, buf_ali, timeout=0.3)
        finally:
            for s in (sock_ali, sock_ayse):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_too_many_from_ip_rejected(self):
        """Connections exceeding MAX_PER_IP receive TOO_MANY_FROM_IP when test_mode is False."""
        srv, thread, port = self._start_server(test_mode=False)
        sockets = []
        extra_sock = None
        extra_buf = bytearray()

        try:
            with self._skip_if_peer_unimplemented():
                for _ in range(MAX_PER_IP):
                    sockets.append(socket.create_connection(("127.0.0.1", port), timeout=3.0))

                deadline = threading.Event()
                for _ in range(50):
                    with srv.clients_lock:
                        if len(srv.all_sessions) >= MAX_PER_IP:
                            break
                    deadline.wait(0.02)

                extra_sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
                reject_pkt = _recv_packet(extra_sock, extra_buf)
                self.assertIsNotNone(reject_pkt)
                self.assertEqual(reject_pkt["type"], "STATUS")
                self.assertEqual(reject_pkt["payload"]["code"], "TOO_MANY_FROM_IP")
                _assert_socket_closed(self, extra_sock, extra_buf)
        finally:
            for s in sockets + ([extra_sock] if extra_sock is not None else []):
                try:
                    s.close()
                except OSError:
                    pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_graceful_shutdown(self):
        """stop() closes the listener and active client sockets and logs 'Server stopped'."""
        srv, thread, port = self._start_server(test_mode=True)
        sock = None
        buf = bytearray()

        try:
            with self._skip_if_peer_unimplemented():
                sock, buf, _, _ = self._login_client(port, "mehmet", mode="register")

                with self.assertLogs("server", level="INFO") as logs:
                    srv.stop()

                self.assertTrue(any("Server stopped" in msg for msg in logs.output))
                _assert_socket_closed(self, sock, buf)
                thread.join(timeout=3.0)
                self.assertFalse(thread.is_alive())
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            srv.stop()

    def test_fifo_broadcast_and_ack_delivery(self):
        """Chat messages are persisted, ACKed to sender, and broadcast in FIFO order."""
        srv, thread, port = self._start_server(test_mode=True)
        sock_ali = None
        sock_ayse = None
        try:
            with self._skip_if_peer_unimplemented():
                sock_ali, buf_ali, _, _ = self._login_client(port, "ali", mode="register")
                sock_ayse, buf_ayse, _, _ = self._login_client(port, "ayse", mode="register")

                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "JOIN")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "USER_LIST")

                msg_ids = [new_msg_id(), new_msg_id(), new_msg_id()]
                texts = ["Birinci mesaj", "İkinci mesaj", "Üçüncü mesaj"]
                for msg_id, text in zip(msg_ids, texts):
                    _send_json(
                        sock_ali,
                        make_packet(
                            "MSG_BROADCAST",
                            sender="spoofed",
                            payload=text,
                            msg_id=msg_id,
                            timestamp="00:00:00",
                        ),
                    )

                acks = [_recv_packet(sock_ali, buf_ali) for _ in msg_ids]
                self.assertTrue(all(p["type"] == "ACK" for p in acks))
                self.assertEqual([p["msg_id"] for p in acks], msg_ids)

                received = [_recv_packet(sock_ayse, buf_ayse) for _ in msg_ids]
                self.assertTrue(all(p["type"] == "MSG_BROADCAST" for p in received))
                self.assertEqual([p["msg_id"] for p in received], msg_ids)
                self.assertEqual([p["payload"] for p in received], texts)
                # S6: server overwrites sender with authenticated username.
                self.assertTrue(all(p["sender"] == "ali" for p in received))

                # Sender does not receive its own MSG_BROADCAST back.
                with self.assertRaises(socket.timeout):
                    _recv_packet(sock_ali, buf_ali, timeout=0.3)

                self.assertEqual(srv.db.count_messages(), len(msg_ids))
        finally:
            for s in (sock_ali, sock_ayse):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_store_before_broadcast_order(self):
        """Dispatcher persists each message to SQLite before broadcasting and drops duplicates."""
        db = Database(":memory:")
        db.init_db()
        try:
            with self._skip_if_peer_unimplemented():
                srv = ChatServer("127.0.0.1", 0, db, test_mode=True)
        except Exception:
            db.close()
            raise

        events = []
        orig_save = db.save_message
        orig_broadcast = srv.broadcast

        def tracked_save(msg_id, sender, receiver, timestamp, payload, created_at):
            events.append(("save", msg_id))
            return orig_save(msg_id, sender, receiver, timestamp, payload, created_at)

        def tracked_broadcast(pkt, exclude=None):
            events.append(("broadcast", pkt["msg_id"]))
            return orig_broadcast(pkt, exclude=exclude)

        db.save_message = tracked_save
        srv.broadcast = tracked_broadcast

        try:
            with self._skip_if_peer_unimplemented():
                srv._running = True
                dispatcher_thread = threading.Thread(target=srv.dispatcher_loop, daemon=True)
                dispatcher_thread.start()

                id1 = new_msg_id()
                id2 = new_msg_id()
                pkt1 = make_packet("MSG_BROADCAST", sender="ali", payload="first", msg_id=id1)
                pkt2 = make_packet("MSG_BROADCAST", sender="ali", payload="second", msg_id=id2)

                srv.message_queue.put((None, pkt1, 1.0))
                srv.message_queue.put((None, pkt1, 1.5))  # duplicate msg_id
                srv.message_queue.put((None, pkt2, 2.0))
                srv.message_queue.put(None)  # shutdown sentinel

                dispatcher_thread.join(timeout=3.0)
                self.assertFalse(dispatcher_thread.is_alive())
                self.assertEqual(
                    events,
                    [
                        ("save", id1),
                        ("broadcast", id1),
                        ("save", id1),
                        ("save", id2),
                        ("broadcast", id2),
                    ],
                )
                self.assertEqual(db.count_messages(), 2)
        finally:
            srv.stop()

    def test_db_failure_allows_retry_without_message_loss(self):
        """If save_message raises on first attempt, msg_id is not marked seen and a retry stores and broadcasts once."""
        srv, thread, port = self._start_server(test_mode=True)
        sock_ali = None
        sock_ayse = None
        try:
            with self._skip_if_peer_unimplemented():
                sock_ali, buf_ali, _, _ = self._login_client(port, "ali", mode="register")
                sock_ayse, buf_ayse, _, _ = self._login_client(port, "ayse", mode="register")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "JOIN")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "USER_LIST")

                orig_save = srv.db.save_message
                first_failure = threading.Event()
                attempts = 0
                broadcasts = []
                orig_broadcast = srv.broadcast

                def flaky_save(msg_id, sender, receiver, timestamp, payload, created_at):
                    nonlocal attempts
                    attempts += 1
                    if attempts == 1:
                        first_failure.set()
                        raise sqlite3.OperationalError("database is locked")
                    return orig_save(msg_id, sender, receiver, timestamp, payload, created_at)

                def tracked_broadcast(pkt, exclude=None):
                    if pkt.get("type") == "MSG_BROADCAST":
                        broadcasts.append(pkt["msg_id"])
                    return orig_broadcast(pkt, exclude=exclude)

                srv.db.save_message = flaky_save
                srv.broadcast = tracked_broadcast

                retry_id = new_msg_id()
                msg_pkt = make_packet("MSG_BROADCAST", payload="Retry me", msg_id=retry_id)

                # First attempt fails inside save_message: no ACK, no DB row, no broadcast.
                with self.assertLogs("server", level="ERROR"):
                    _send_json(sock_ali, msg_pkt)
                    self.assertTrue(first_failure.wait(timeout=3.0))
                    srv.message_queue.join()

                self.assertEqual(srv.db.count_messages(), 0)
                self.assertEqual(broadcasts, [])
                with self.assertRaises(socket.timeout):
                    _recv_packet(sock_ali, buf_ali, timeout=0.15)

                # Client retries the exact same msg_id: succeeds, stores once, ACKs, and broadcasts once.
                _send_json(sock_ali, msg_pkt)
                ack = _recv_packet(sock_ali, buf_ali)
                self.assertEqual(ack["type"], "ACK")
                self.assertEqual(ack["msg_id"], retry_id)

                delivered = _recv_packet(sock_ayse, buf_ayse)
                self.assertEqual(delivered["type"], "MSG_BROADCAST")
                self.assertEqual(delivered["msg_id"], retry_id)
                self.assertEqual(delivered["payload"], "Retry me")

                self.assertEqual(srv.db.count_messages(), 1)
                self.assertEqual(broadcasts, [retry_id])
        finally:
            for s in (sock_ali, sock_ayse):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_private_message_and_unknown_user(self):
        """MSG_PRIVATE delivers only to target, rejects unknown users, and stores for offline users."""
        srv, thread, port = self._start_server(test_mode=True)
        sock_ali = None
        sock_ayse = None
        sock_mehmet = None
        sock_mehmet2 = None
        try:
            with self._skip_if_peer_unimplemented():
                sock_ali, buf_ali, _, _ = self._login_client(port, "ali", mode="register")
                sock_ayse, buf_ayse, _, _ = self._login_client(port, "ayse", mode="register")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "JOIN")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "USER_LIST")

                sock_mehmet, buf_mehmet, _, _ = self._login_client(port, "mehmet", mode="register")
                for s, b in ((sock_ali, buf_ali), (sock_ayse, buf_ayse)):
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "JOIN")
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "USER_LIST")

                # Online private message ali -> ayse
                dm_id = new_msg_id()
                _send_json(
                    sock_ali,
                    make_packet("MSG_PRIVATE", receiver="ayse", payload="Gizli selam", msg_id=dm_id),
                )
                ack = _recv_packet(sock_ali, buf_ali)
                self.assertEqual(ack["type"], "ACK")
                self.assertEqual(ack["msg_id"], dm_id)

                dm_for_ayse = _recv_packet(sock_ayse, buf_ayse)
                self.assertEqual(dm_for_ayse["type"], "MSG_PRIVATE")
                self.assertEqual(dm_for_ayse["sender"], "ali")
                self.assertEqual(dm_for_ayse["receiver"], "ayse")
                self.assertEqual(dm_for_ayse["payload"], "Gizli selam")

                with self.assertRaises(socket.timeout):
                    _recv_packet(sock_mehmet, buf_mehmet, timeout=0.3)

                # Unknown receiver returns UNKNOWN_USER with no ACK and no DB write.
                _send_json(
                    sock_ali,
                    make_packet("MSG_PRIVATE", receiver="hayalet", payload="Kimse", msg_id=new_msg_id()),
                )
                err_pkt = _recv_packet(sock_ali, buf_ali)
                self.assertEqual(err_pkt["type"], "STATUS")
                self.assertEqual(err_pkt["payload"]["code"], "UNKNOWN_USER")
                self.assertEqual(srv.db.count_messages(), 1)

                # Offline DM: mehmet logs out, ali sends DM, mehmet logs back in and sees it in HISTORY.
                _send_json(sock_mehmet, make_packet("LOGOUT"))
                _assert_socket_closed(self, sock_mehmet, buf_mehmet)
                for s, b in ((sock_ali, buf_ali), (sock_ayse, buf_ayse)):
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "LEAVE")
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "USER_LIST")

                offline_id = new_msg_id()
                _send_json(
                    sock_ali,
                    make_packet(
                        "MSG_PRIVATE", receiver="mehmet", payload="Çevrimdışı DM", msg_id=offline_id
                    ),
                )
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["type"], "ACK")

                sock_mehmet2, buf_mehmet2, _, hist_pkt = self._login_client(
                    port, "mehmet", mode="login"
                )
                self.assertEqual([m["msg_id"] for m in hist_pkt["payload"]], [offline_id])
                self.assertEqual(hist_pkt["payload"][0]["payload"], "Çevrimdışı DM")
        finally:
            for s in (sock_ali, sock_ayse, sock_mehmet, sock_mehmet2):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_login_and_explicit_history_delivery(self):
        """LOGIN sends visible history oldest-first, and explicit HISTORY requests return the same."""
        srv, thread, port = self._start_server(test_mode=True)
        sock_ali = None
        sock_ayse = None
        sock_mehmet = None
        sock_ali2 = None
        try:
            with self._skip_if_peer_unimplemented():
                sock_ali, buf_ali, _, _ = self._login_client(port, "ali", mode="register")
                sock_ayse, buf_ayse, _, _ = self._login_client(port, "ayse", mode="register")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "JOIN")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "USER_LIST")

                sock_mehmet, buf_mehmet, _, _ = self._login_client(port, "mehmet", mode="register")
                for s, b in ((sock_ali, buf_ali), (sock_ayse, buf_ayse)):
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "JOIN")
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "USER_LIST")

                # Seed group message, ali->ayse DM, and ayse->mehmet DM (hidden from ali).
                _send_json(
                    sock_ali,
                    make_packet("MSG_BROADCAST", payload="Genel 1", msg_id=new_msg_id()),
                )
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["type"], "ACK")
                self.assertEqual(_recv_packet(sock_ayse, buf_ayse)["payload"], "Genel 1")
                self.assertEqual(_recv_packet(sock_mehmet, buf_mehmet)["payload"], "Genel 1")

                _send_json(
                    sock_ayse,
                    make_packet("MSG_PRIVATE", receiver="mehmet", payload="Özel gizli", msg_id=new_msg_id()),
                )
                self.assertEqual(_recv_packet(sock_ayse, buf_ayse)["type"], "ACK")
                self.assertEqual(_recv_packet(sock_mehmet, buf_mehmet)["payload"], "Özel gizli")

                _send_json(
                    sock_ayse,
                    make_packet("MSG_PRIVATE", receiver="ali", payload="Ali için özel", msg_id=new_msg_id()),
                )
                self.assertEqual(_recv_packet(sock_ayse, buf_ayse)["type"], "ACK")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"], "Ali için özel")

                # Logout ali, then log back in to check automatic login HISTORY.
                _send_json(sock_ali, make_packet("LOGOUT"))
                _assert_socket_closed(self, sock_ali, buf_ali)
                for s, b in ((sock_ayse, buf_ayse), (sock_mehmet, buf_mehmet)):
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "LEAVE")
                    self.assertEqual(_recv_packet(s, b)["payload"]["code"], "USER_LIST")

                sock_ali2, buf_ali2, _, login_hist = self._login_client(port, "ali", mode="login")
                self.assertEqual(
                    [m["payload"] for m in login_hist["payload"]],
                    ["Genel 1", "Ali için özel"],
                )

                # Explicit HISTORY packet returns the same visible messages.
                _send_json(sock_ali2, make_packet("HISTORY"))
                explicit_hist = _recv_packet(sock_ali2, buf_ali2)
                self.assertIsNotNone(explicit_hist)
                self.assertEqual(explicit_hist["type"], "HISTORY")
                self.assertEqual(
                    [m["payload"] for m in explicit_hist["payload"]],
                    ["Genel 1", "Ali için özel"],
                )
        finally:
            for s in (sock_ali, sock_ayse, sock_mehmet, sock_ali2):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_malformed_and_rate_limited_packets(self):
        """Malformed JSON, pre-login chat, invalid text, and rate-limit floods return STATUS without crashing."""
        srv, thread, port = self._start_server(test_mode=False)
        sock = None
        buf = bytearray()
        try:
            with self._skip_if_peer_unimplemented():
                sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)

                # Non-login packet before authentication -> NOT_AUTH.
                _send_json(
                    sock,
                    make_packet("MSG_BROADCAST", payload="erken", msg_id=new_msg_id()),
                )
                not_auth = _recv_packet(sock, buf)
                self.assertEqual(not_auth["type"], "STATUS")
                self.assertEqual(not_auth["payload"]["code"], "NOT_AUTH")

                # Broken JSON -> BAD_PACKET, worker stays alive.
                sock.sendall(b"{broken-json\n")
                bad_json = _recv_packet(sock, buf)
                self.assertEqual(bad_json["type"], "STATUS")
                self.assertEqual(bad_json["payload"]["code"], "BAD_PACKET")

                # Login now succeeds on the same connection.
                _send_json(
                    sock,
                    make_packet(
                        "LOGIN",
                        payload={"username": "ali", "password": "secret123", "mode": "register"},
                    ),
                )
                self.assertEqual(_recv_packet(sock, buf)["payload"]["code"], "LOGIN_OK")
                self.assertEqual(_recv_packet(sock, buf)["type"], "HISTORY")

                # Oversized text -> BAD_PACKET.
                _send_json(
                    sock,
                    make_packet("MSG_BROADCAST", payload="x" * (MAX_TEXT_CHARS + 1), msg_id=new_msg_id()),
                )
                too_long = _recv_packet(sock, buf)
                self.assertEqual(too_long["type"], "STATUS")
                self.assertEqual(too_long["payload"]["code"], "BAD_PACKET")

                # Exceed RATE_LIMIT_PER_SEC in a single burst -> excess packets get RATE_LIMIT.
                burst_count = RATE_LIMIT_PER_SEC + 3
                for idx in range(burst_count):
                    _send_json(
                        sock,
                        make_packet("MSG_BROADCAST", payload=f"msg-{idx}", msg_id=new_msg_id()),
                    )

                responses = [_recv_packet(sock, buf) for _ in range(burst_count)]
                ack_count = sum(1 for r in responses if r["type"] == "ACK")
                rate_limited = [
                    r for r in responses if r["type"] == "STATUS" and r["payload"]["code"] == "RATE_LIMIT"
                ]
                self.assertEqual(ack_count, RATE_LIMIT_PER_SEC)
                self.assertEqual(len(rate_limited), burst_count - RATE_LIMIT_PER_SEC)

                # Worker is still healthy and answers PING.
                _send_json(sock, make_packet("PING"))
                self.assertEqual(_recv_packet(sock, buf)["type"], "PONG")
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_disconnect_and_logout_cleanup(self):
        """LOGOUT and abrupt disconnects clean up sessions, all_sessions, ip_counts, and notify peers."""
        srv, thread, port = self._start_server(test_mode=True)
        sock_ali = None
        sock_ayse = None
        try:
            with self._skip_if_peer_unimplemented():
                sock_ali, buf_ali, _, _ = self._login_client(port, "ali", mode="register")
                sock_ayse, buf_ayse, _, _ = self._login_client(port, "ayse", mode="register")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "JOIN")
                self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "USER_LIST")

                # Clean LOGOUT for ayse.
                _send_json(sock_ayse, make_packet("LOGOUT"))
                _assert_socket_closed(self, sock_ayse, buf_ayse)

                leave_pkt = _recv_packet(sock_ali, buf_ali)
                self.assertEqual(leave_pkt["type"], "STATUS")
                self.assertEqual(leave_pkt["payload"]["code"], "LEAVE")
                self.assertEqual(leave_pkt["payload"]["text"], "ayse")

                ulist_pkt = _recv_packet(sock_ali, buf_ali)
                self.assertEqual(ulist_pkt["type"], "STATUS")
                self.assertEqual(ulist_pkt["payload"]["code"], "USER_LIST")
                self.assertEqual(ulist_pkt["payload"]["users"], ["ali"])

                # Abrupt socket close for ali.
                sock_ali.close()
                sock_ali = None

                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    with srv.clients_lock:
                        if not srv.sessions and not srv.all_sessions and not srv.ip_counts:
                            break
                    time.sleep(0.02)

                with srv.clients_lock:
                    self.assertEqual(srv.sessions, {})
                    self.assertEqual(srv.all_sessions, set())
                    self.assertEqual(srv.ip_counts, {})
        finally:
            for s in (sock_ali, sock_ayse):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            srv.stop()
            thread.join(timeout=3.0)


if __name__ == "__main__":
    unittest.main()

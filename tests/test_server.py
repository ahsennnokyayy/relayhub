"""Unit tests for server.py.

Owner: Group 4 (Elif Dalmış & Zeynep Erva Depeler)
Contract: GOREVLER.md tasks 4A and 4D.
Run all tests from the repository root: python -m unittest discover tests -v
"""

import os
import socket
import sys
import threading
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from database import Database
from protocol import (
    IDLE_TIMEOUT_SEC,
    MAX_PER_IP,
    PING_INTERVAL_SEC,
    RECV_BUFSIZE,
    decode_line,
    encode_packet,
    make_packet,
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

    def _start_server(self, test_mode=True):
        """Start ChatServer on 127.0.0.1 with an ephemeral port (port=0)."""
        db = Database(":memory:")
        db.init_db()
        try:
            srv = ChatServer("127.0.0.1", 0, db, test_mode=test_mode)
        except NotImplementedError as exc:
            db.close()
            raise unittest.SkipTest("Peer module not implemented yet") from exc
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        port = srv.wait_until_ready(timeout=5.0)
        return srv, thread, port

    def test_kicked_on_duplicate_login(self):
        """Second login for an online user sends STATUS KICKED to first and keeps second active."""
        try:
            srv, thread, port = self._start_server(test_mode=True)
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc

        sock1 = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        sock2 = None
        buf1 = bytearray()
        buf2 = bytearray()

        try:
            # First client registers and logs in as "ali".
            _send_json(
                sock1,
                make_packet(
                    "LOGIN",
                    payload={"username": "ali", "password": "secret123", "mode": "register"},
                ),
            )
            pkt1 = _recv_packet(sock1, buf1)
            self.assertIsNotNone(pkt1)
            self.assertEqual(pkt1["type"], "STATUS")
            self.assertEqual(pkt1["payload"]["code"], "LOGIN_OK")
            self.assertIn("ali", pkt1["payload"]["users"])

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

            # Second client must receive LOGIN_OK and remain active (responds to PING).
            pkt2 = _recv_packet(sock2, buf2)
            self.assertIsNotNone(pkt2)
            self.assertEqual(pkt2["type"], "STATUS")
            self.assertEqual(pkt2["payload"]["code"], "LOGIN_OK")
            self.assertIn("ali", pkt2["payload"]["users"])

            _send_json(sock2, make_packet("PING"))
            pong_pkt = _recv_packet(sock2, buf2)
            self.assertIsNotNone(pong_pkt)
            self.assertEqual(pong_pkt["type"], "PONG")
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc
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
        try:
            srv, thread, port = self._start_server(test_mode=True)
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc

        sock_ali = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        sock_ayse = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        buf_ali = bytearray()
        buf_ayse = bytearray()

        try:
            _send_json(
                sock_ali,
                make_packet(
                    "LOGIN",
                    payload={"username": "ali", "password": "secret123", "mode": "register"},
                ),
            )
            self.assertEqual(_recv_packet(sock_ali, buf_ali)["payload"]["code"], "LOGIN_OK")

            _send_json(
                sock_ayse,
                make_packet(
                    "LOGIN",
                    payload={"username": "ayse", "password": "secret123", "mode": "register"},
                ),
            )
            self.assertEqual(_recv_packet(sock_ayse, buf_ayse)["payload"]["code"], "LOGIN_OK")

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
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc
        finally:
            for s in (sock_ali, sock_ayse):
                try:
                    s.close()
                except OSError:
                    pass
            srv.stop()
            thread.join(timeout=3.0)

    def test_too_many_from_ip_rejected(self):
        """Connections exceeding MAX_PER_IP receive TOO_MANY_FROM_IP when test_mode is False."""
        try:
            srv, thread, port = self._start_server(test_mode=False)
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc

        sockets = []
        extra_sock = None
        extra_buf = bytearray()

        try:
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
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc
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
        try:
            srv, thread, port = self._start_server(test_mode=True)
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc

        sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
        buf = bytearray()

        try:
            _send_json(
                sock,
                make_packet(
                    "LOGIN",
                    payload={"username": "mehmet", "password": "secret123", "mode": "register"},
                ),
            )
            self.assertEqual(_recv_packet(sock, buf)["payload"]["code"], "LOGIN_OK")

            with self.assertLogs("server", level="INFO") as logs:
                srv.stop()

            self.assertTrue(any("Server stopped" in msg for msg in logs.output))
            _assert_socket_closed(self, sock, buf)
            thread.join(timeout=3.0)
            self.assertFalse(thread.is_alive())
        except NotImplementedError as exc:
            raise unittest.SkipTest("Peer module not implemented yet") from exc
        finally:
            try:
                sock.close()
            except OSError:
                pass
            srv.stop()


if __name__ == "__main__":
    unittest.main()

"""Unit tests for client_net.py (Group 3). Uses a tiny fake server in a thread."""

import os
import queue
import socket
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from client_net import ClientConnection
from protocol import encode_packet, make_packet, status_packet
from reliability import PacketBuffer


class FakeServer:
    """Accepts connections, answers LOGIN with LOGIN_OK and MSG_* with ACK."""

    def __init__(self, drop_first=False, login_reply="LOGIN_OK"):
        self.drop_first = drop_first
        self.login_reply = login_reply
        self.logins = []
        self.stopping = threading.Event()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.count = 0
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self):
        while not self.stopping.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            n = self.count
            self.count += 1
            threading.Thread(target=self._handle, args=(conn, n), daemon=True).start()

    def _handle(self, conn, n):
        conn.settimeout(0.2)
        buf = PacketBuffer()
        while not self.stopping.is_set():
            try:
                data = conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                break
            for pkt in buf.feed(data):
                if pkt["type"] == "LOGIN":
                    self.logins.append(pkt["payload"])
                    conn.sendall(encode_packet(
                        status_packet(self.login_reply, "x",
                                      users=["ali", "ayse"] if n == 0 else ["ayse"])))
                    if self.drop_first and n == 0:
                        conn.close()
                        return
                elif pkt["type"] in ("MSG_BROADCAST", "MSG_PRIVATE"):
                    conn.sendall(encode_packet(
                        make_packet("ACK", sender="SERVER", msg_id=pkt["msg_id"])))
        conn.close()

    def close(self):
        self.stopping.set()
        self.listener.close()


def wait_for(q, name, timeout=8.0):
    """Return the first event called `name`, plus every event seen on the way."""
    seen = []
    while True:
        try:
            ev = q.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"no {name!r} event; saw {seen}")
        seen.append(ev)
        if ev[0] == name:
            return ev, seen


class TestClientConnection(unittest.TestCase):
    def setUp(self):
        self.events = queue.Queue()
        self.conns = []

    def tearDown(self):
        for c in self.conns:
            c.logout()

    def make(self, server, mode="login"):
        conn = ClientConnection("127.0.0.1", server.port, "ayse", "secret1", mode, self.events)
        self.conns.append(conn)
        return conn

    def test_reconnects_after_server_drops_connection(self):
        server = FakeServer(drop_first=True)
        self.addCleanup(server.close)
        self.make(server, mode="register").start()
        ev, _ = wait_for(self.events, "login_ok")
        self.assertEqual(ev[1], ["ali", "ayse"])
        wait_for(self.events, "disconnected")
        wait_for(self.events, "reconnecting")
        wait_for(self.events, "reconnected")
        # the LOGIN_OK of the reconnect lists only "ayse" ("ali" left while we were offline)
        ev, _ = wait_for(self.events, "users")
        self.assertEqual(ev[1], ["ayse"])
        # first LOGIN uses the given mode, reconnects always use "login"
        self.assertEqual([p["mode"] for p in server.logins], ["register", "login"])

    def test_send_chat_gets_ack_and_rtt(self):
        server = FakeServer()
        self.addCleanup(server.close)
        conn = self.make(server)
        conn.start()
        wait_for(self.events, "login_ok")
        msg_id = conn.send_chat("Merhaba şğ 😀")
        ev, _ = wait_for(self.events, "ack")
        self.assertEqual(ev[1], msg_id)
        self.assertEqual(len(conn.rtt_log), 1)
        self.assertEqual(conn.rtt_log[0][0], msg_id)
        self.assertGreater(conn.rtt_log[0][2], 0)

    def test_login_fail_ends_without_retry(self):
        server = FakeServer(login_reply="LOGIN_FAIL")
        self.addCleanup(server.close)
        self.make(server).start()
        ev, _ = wait_for(self.events, "login_fail")
        self.assertEqual(ev[1], "LOGIN_FAIL")
        self.assertTrue(self.events.empty())

    def test_unreachable_server_reports_login_fail(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()  # nothing listens on this port now
        conn = ClientConnection("127.0.0.1", port, "ayse", "secret1", "login", self.events)
        conn.start()
        ev, _ = wait_for(self.events, "login_fail")
        self.assertEqual(ev[1], "CONNECT_FAILED")


if __name__ == "__main__":
    unittest.main()
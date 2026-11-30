"""Client network engine (no Tkinter). Used by client.py and tools/stress_test.py.

Owner: Group 3 (Ece Sude Öztürk & Rana Kaplan)
Contract: PROTOKOL.md section 6.5 (event list), GOREVLER.md task 3B.
"""

import queue
import socket
import threading
import time

from protocol import make_packet, new_msg_id
from reliability import Heartbeat, PacketBuffer, PendingTracker, backoff_delay, send_packet


class ClientConnection:
    """Connects, logs in, sends chat messages, and pushes events to event_queue."""

    def __init__(self, host, port, username, password, mode, event_queue,
                 use_tls=False, cafile=None):
        self.rtt_log = []  # (msg_id, packet_bytes, rtt_ms) for performance tests
        raise NotImplementedError("Group 3")

    def start(self):
        """Start the background network thread and return immediately."""
        raise NotImplementedError("Group 3")

    def send_chat(self, text, receiver=""):
        """Queue and send a chat message. Thread-safe. Return its msg_id."""
        raise NotImplementedError("Group 3")

    def request_history(self):
        raise NotImplementedError("Group 3")

    def logout(self):
        """Send LOGOUT and stop without reconnecting."""
        raise NotImplementedError("Group 3")

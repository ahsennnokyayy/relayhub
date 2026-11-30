"""Tkinter GUI client. Only the main thread touches widgets.

Owner: Group 5 (Beyza Aksöz & Beyzanur Çevik)
Contract: PROTOKOL.md section 6.5 (events from ClientConnection), GOREVLER.md tasks 5A-5D.

Usage:
    python client.py [--host 127.0.0.1] [--port 5000] [--user ayse]
    (or double-click istemciyi_baslat.bat; demo_baslat.bat opens 3 clients)
The options only pre-fill the login form; the password is always typed by the user.
"""

import argparse
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from protocol import DEFAULT_PORT, MAX_TEXT_CHARS

POLL_MS = 50


def format_message_line(pkt, me):
    """Return the text shown for one message, e.g. "[14:32:05] ayse: Merhaba"."""
    raise NotImplementedError("Group 5")


class LoginWindow:
    """Server IP, port, username, password, TLS option; Login and Register buttons."""

    def __init__(self, root, on_success, host="127.0.0.1", port=DEFAULT_PORT, username=""):
        raise NotImplementedError("Group 5")


class ChatWindow:
    """User list (left), conversation (center), input box with counter (bottom), status bar."""

    def __init__(self, root, conn, event_queue, username):
        raise NotImplementedError("Group 5")

    def process_events(self):
        """Read all events from event_queue, update widgets, reschedule with root.after(POLL_MS)."""
        raise NotImplementedError("Group 5")

    def handle_event(self, event):
        """Apply one event to the UI state (kept separate so it can be unit tested)."""
        raise NotImplementedError("Group 5")


def parse_args(argv=None):
    """Optional values used to pre-fill the login window."""
    parser = argparse.ArgumentParser(description="RelayHub chat client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--user", default="")
    return parser.parse_args(argv)


def main():
    args = parse_args()
    raise NotImplementedError("Group 5")


if __name__ == "__main__":
    main()

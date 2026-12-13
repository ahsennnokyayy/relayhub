"""Tkinter GUI client. Only the main thread touches widgets.

Owner: Group 5 (Beyza Aksöz & Beyzanur Çevik)
Contract: PROTOKOL.md section 6.5 (events from ClientConnection), GOREVLER.md tasks 5A-5D.

Usage:
    python client.py [--host 127.0.0.1] [--port 5000] [--user ayse]
    (or double-click istemciyi_baslat.bat; demo_baslat.bat opens 3 clients)
The options only pre-fill the login form; the password is always typed by the user.
"""

import argparse
import logging
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from client_net import ClientConnection
from protocol import (
    DEFAULT_PORT,
    DEFAULT_ROLE,
    LOCKOUT_SEC,
    MAX_TEXT_CHARS,
    PASSWORD_MAX,
    PASSWORD_MIN,
    ROLES,
    ProtocolError,
    now_hhmmss,
)
from security import sanitize_text, validate_password, validate_username

log = logging.getLogger(__name__)

POLL_MS = 50

# --- Conversation keys and display constants -------------------------------
GENERAL = ""                 # conversation key for the General Chat
GENERAL_LABEL = "# General Chat"
PENDING_ICON = "\u23f3"       # hourglass, shown while a message awaits ACK
ACK_ICON = "\u2713"           # check mark, shown once the server ACKs
FAILED_ICON = "\u2717 Not delivered"

# --- English messages for every login_fail code ----------------------------
LOGIN_ERROR_MESSAGES = {
    "LOGIN_FAIL": "Incorrect username or password.",
    "LOCKED": f"Too many failed attempts. This account is locked for {LOCKOUT_SEC} seconds.",
    "USER_EXISTS": "That username is already registered. Choose another one or log in instead.",
    "INVALID_INPUT": "Invalid username or password format.",
    "SERVER_FULL": "The server is full. Please try again later.",
    "TOO_MANY_FROM_IP": "Too many connections from this computer. Please try again later.",
    "LOGIN_TIMEOUT": "The server did not answer in time. Please try again.",
    "CONNECT_FAILED": "Could not connect to the server. Check the IP address, the port, and your firewall.",
}


def format_login_error(code, text=""):
    """Return a clear English message for a login_fail event (code, text)."""
    return LOGIN_ERROR_MESSAGES.get(code, text or code)


def format_kicked_message(text=""):
    """Return the warning dialog message for STATUS KICKED, preserving the server reason."""
    reason = (text or "").strip()
    if reason:
        return f"You were disconnected from the server.\nReason: {reason}"
    return "You were disconnected from the server (logged in from another location or kicked by an admin)."


def parse_command(text):
    """Parse an admin slash command (/kick, /role).

    Return None for normal chat messages (not starting with '/'), otherwise a dict:
        {"cmd": "kick", "username": target}
        {"cmd": "role", "username": target, "role": role}
        {"cmd": "error", "message": explanation}
    """
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    parts = stripped.split()
    cmd = parts[0].lower()
    if cmd == "/kick":
        if len(parts) != 2:
            return {"cmd": "error", "message": "Usage: /kick <username>"}
        target = parts[1]
        if not validate_username(target):
            return {"cmd": "error", "message": f"Invalid username: {target}"}
        return {"cmd": "kick", "username": target}
    if cmd == "/role":
        if len(parts) != 3:
            return {"cmd": "error", "message": "Usage: /role <username> <admin|user|viewer>"}
        target = parts[1]
        new_role = parts[2].lower()
        if not validate_username(target):
            return {"cmd": "error", "message": f"Invalid username: {target}"}
        if new_role not in ROLES:
            allowed = ", ".join(ROLES)
            return {"cmd": "error", "message": f"Unknown role '{new_role}'. Must be one of: {allowed}."}
        return {"cmd": "role", "username": target, "role": new_role}
    return {
        "cmd": "error",
        "message": f"Unknown command '{cmd}'. Available admin commands: /kick <username>, /role <username> <admin|user|viewer>",
    }


def format_message_line(pkt, me):
    """Return the text shown for one message, e.g. "[14:32:05] ayse: Hello"."""
    timestamp = pkt.get("timestamp", "")
    sender = pkt.get("sender", "")
    text = pkt.get("payload", "")
    return f"[{timestamp}] {sender}: {text}"


# ---------------------------------------------------------------------------
# Pure-Python conversation/event model (no Tkinter). Kept separate so it can
# be exercised headlessly by tests/test_client_logic.py.
# ---------------------------------------------------------------------------
class ChatState:
    """Holds every conversation, the unread counters, user role and online user list.

    ChatWindow owns one ChatState and redraws its widgets from it; nothing in
    this class touches Tkinter, so it can be unit tested on its own.
    """

    def __init__(self, username, role=DEFAULT_ROLE):
        """Create an empty state for a freshly logged-in user."""
        self.username = username
        self.role = role if role in ROLES else DEFAULT_ROLE
        self._role_seen = False
        self.active = GENERAL
        self.online_users = []             # usernames online now, excluding self
        self.offline_with_history = set()  # peers with a private chat (kept visible when offline)
        self.conversations = {GENERAL: []}   # key -> list of entry dicts
        self.seen_ids = {GENERAL: set()}     # key -> set of msg_id already shown
        self.unread = {GENERAL: 0}           # key -> unread count
        self.msg_index = {}                  # msg_id -> (key, index in conversations[key])
        self.connection = {"state": "connected", "attempt": 0, "delay": 0, "reason": ""}

    # -- role helpers ---------------------------------------------------
    def can_send(self):
        """Return True if the current role is allowed to send chat messages."""
        return self.role != "viewer"

    def is_admin(self):
        """Return True if the current role can issue /kick and /role commands."""
        return self.role == "admin"

    # -- helpers --------------------------------------------------------
    def _ensure_conv(self, key):
        """Make sure bookkeeping dicts have an entry for conversation `key`."""
        if key not in self.conversations:
            self.conversations[key] = []
            self.seen_ids[key] = set()
            self.unread[key] = 0

    def conversation_key_for(self, pkt):
        """Return "" for a broadcast message, else the private peer's username."""
        receiver = pkt.get("receiver", "")
        if not receiver or pkt.get("type") == "MSG_BROADCAST":
            return GENERAL
        sender = pkt.get("sender", "")
        return receiver if sender == self.username else sender

    def visible_rows(self):
        """Return [(key, label, unread)] for the left panel, General Chat first."""
        rows = [(GENERAL, GENERAL_LABEL, self.unread.get(GENERAL, 0))]
        for peer in sorted(self.online_users):
            if peer != self.username:
                rows.append((peer, peer, self.unread.get(peer, 0)))
        offline_only = self.offline_with_history - set(self.online_users)
        for peer in sorted(offline_only):
            rows.append((peer, f"{peer} (offline)", self.unread.get(peer, 0)))
        return rows

    def select(self, key):
        """Mark `key` as the active conversation and clear its unread count."""
        self._ensure_conv(key)
        self.active = key
        self.unread[key] = 0

    # -- incoming message / history --------------------------------------
    def _append_message(self, key, pkt, mine, status=None):
        """Append one chat-message entry to conversation `key`. Return the entry."""
        if status is None:
            status = "pending" if mine else None
        entry = {
            "kind": "message",
            "msg_id": pkt.get("msg_id", ""),
            "line": format_message_line(pkt, self.username),
            "mine": mine,
            "status": status,
        }
        self.conversations[key].append(entry)
        if entry["msg_id"]:
            self.msg_index[entry["msg_id"]] = (key, len(self.conversations[key]) - 1)
        return entry

    def add_incoming(self, pkt, count_unread=True, from_history=False):
        """Add a message received from the server. Return (key, entry) or None if duplicate."""
        key = self.conversation_key_for(pkt)
        self._ensure_conv(key)
        msg_id = pkt.get("msg_id", "")
        if msg_id and msg_id in self.seen_ids[key]:
            return None  # already shown (reconnect history, retried ACK, etc.)
        if msg_id:
            self.seen_ids[key].add(msg_id)
        mine = pkt.get("sender", "") == self.username
        status = ("ack" if from_history else "pending") if mine else None
        entry = self._append_message(key, pkt, mine, status=status)
        if count_unread and key != self.active:
            self.unread[key] = self.unread.get(key, 0) + 1
        if key != GENERAL:
            self.offline_with_history.add(key)
        return key, entry

    def add_history(self, messages):
        """Add every chunked HISTORY packet's messages, skipping duplicates by msg_id."""
        added = []
        for pkt in messages:
            result = self.add_incoming(pkt, count_unread=False, from_history=True)
            if result is not None:
                added.append(result)
        return added

    def add_own_message(self, msg_id, text, receiver, timestamp):
        """Append the local echo of a message this user just sent (status starts pending)."""
        key = receiver or GENERAL
        self._ensure_conv(key)
        pkt = {
            "sender": self.username, "receiver": receiver,
            "timestamp": timestamp, "payload": text, "msg_id": msg_id,
        }
        if msg_id:
            self.seen_ids[key].add(msg_id)
        if key != GENERAL:
            self.offline_with_history.add(key)
        return key, self._append_message(key, pkt, mine=True)

    def add_system_line(self, key, text):
        """Append a gray/italic system line (join, leave, status, reconnect notice)."""
        self._ensure_conv(key)
        entry = {"kind": "system", "msg_id": "", "line": text, "mine": False, "status": None}
        self.conversations[key].append(entry)
        return entry

    # -- delivery status ---------------------------------------------------
    def set_status(self, msg_id, status):
        """Update a previously-sent message's delivery status. Return its (key, entry)."""
        location = self.msg_index.get(msg_id)
        if location is None:
            return None
        key, idx = location
        entry = self.conversations[key][idx]
        entry["status"] = status
        return key, entry

    # -- server events -------------------------------------------------
    def handle_event(self, event):
        """Apply one ClientConnection event to the state. Return a dict describing the change."""
        name = event[0]
        if name == "message":
            result = self.add_incoming(event[1])
            if result is None:
                return {"type": name, "duplicate": True}
            key, entry = result
            return {"type": name, "key": key, "entry": entry}
        if name == "history":
            added = self.add_history(event[1])
            return {"type": name, "added": added}
        if name == "role":
            new_role = event[1]
            if new_role not in ROLES:
                return {"type": name, "role": self.role, "changed": False, "entry": None}
            changed = self._role_seen and new_role != self.role
            self.role = new_role
            self._role_seen = True
            entry = None
            if changed:
                target = self.active if self.active in self.conversations else GENERAL
                entry = self.add_system_line(target, f"Your role was changed to {new_role}.")
            return {"type": name, "role": new_role, "changed": changed, "entry": entry}
        if name == "users":
            users = [u for u in event[1] if u != self.username]
            self.online_users = users
            return {"type": name, "users": users}
        if name == "join":
            peer = event[1]
            if peer not in self.online_users and peer != self.username:
                self.online_users.append(peer)
            entry = self.add_system_line(GENERAL, f"{peer} joined the chat.")
            return {"type": name, "entry": entry}
        if name == "leave":
            peer = event[1]
            if peer in self.online_users:
                self.online_users.remove(peer)
            entry = self.add_system_line(GENERAL, f"{peer} left the chat.")
            return {"type": name, "entry": entry}
        if name == "ack":
            result = self.set_status(event[1], "ack")
            return {"type": name, "result": result}
        if name == "not_delivered":
            result = self.set_status(event[1], "failed")
            return {"type": name, "result": result}
        if name == "status":
            code, text = event[1], event[2]
            target = self.active if self.active in self.conversations else GENERAL
            entry = self.add_system_line(target, f"System: {text or code}")
            return {"type": name, "code": code, "text": text, "entry": entry}
        if name == "disconnected":
            self.connection = {"state": "disconnected", "attempt": 0, "delay": 0, "reason": event[1]}
            return {"type": name}
        if name == "reconnecting":
            self.connection = {"state": "reconnecting", "attempt": event[1], "delay": event[2], "reason": ""}
            return {"type": name}
        if name == "reconnected":
            self.connection = {"state": "connected", "attempt": 0, "delay": 0, "reason": ""}
            entry = self.add_system_line(GENERAL, "Reconnected to the server.")
            return {"type": name, "entry": entry}
        return {"type": name}


# ---------------------------------------------------------------------------
# Tkinter widgets
# ---------------------------------------------------------------------------
class LoginWindow:
    """Server IP, port, username, password, TLS option; Login and Register buttons."""

    def __init__(self, root, on_success, host="127.0.0.1", port=DEFAULT_PORT, username=""):
        """Build the login form and pre-fill host/port/username from the CLI args."""
        self.root = root
        self.on_success = on_success
        self.conn = None
        self.event_queue = None
        self._poll_job = None

        root.title("RelayHub — Login")
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        frame = ttk.Frame(root, padding=16)
        frame.grid(row=0, column=0, sticky="nsew")

        self.host_var = tk.StringVar(value=host)
        self.port_var = tk.StringVar(value=str(port))
        self.user_var = tk.StringVar(value=username)
        self.pass_var = tk.StringVar(value="")
        self.tls_var = tk.BooleanVar(value=False)
        self.cafile_var = tk.StringVar(value="")

        def row(label, var, r, show=None):
            ttk.Label(frame, text=label).grid(row=r, column=0, sticky="w", pady=2)
            entry = ttk.Entry(frame, textvariable=var, show=show, width=28)
            entry.grid(row=r, column=1, sticky="we", pady=2)
            return entry

        row("Server IP:", self.host_var, 0)
        row("Port:", self.port_var, 1)
        self.user_entry = row("Username:", self.user_var, 2)
        self.pass_entry = row("Password:", self.pass_var, 3, show="*")

        self.tls_check = ttk.Checkbutton(
            frame, text="Use TLS (TLS 1.3)", variable=self.tls_var, command=self._on_tls_toggle)
        self.tls_check.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 2))

        self.cafile_label = ttk.Label(frame, textvariable=self.cafile_var, foreground="gray")
        self.cafile_button = ttk.Button(frame, text="Select CA certificate...", command=self._choose_cafile)
        self.cafile_button.grid(row=5, column=0, sticky="w")
        self.cafile_label.grid(row=5, column=1, sticky="w")
        self.cafile_button.state(["disabled"])

        self.status_var = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.status_var, foreground="red").grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(8, 0))

        button_row = ttk.Frame(frame)
        button_row.grid(row=7, column=0, columnspan=2, pady=(10, 0))
        self.login_button = ttk.Button(button_row, text="Login", command=lambda: self._submit("login"))
        self.register_button = ttk.Button(button_row, text="Register", command=lambda: self._submit("register"))
        self.login_button.grid(row=0, column=0, padx=4)
        self.register_button.grid(row=0, column=1, padx=4)

        self._inputs = [self.user_entry, self.pass_entry, self.tls_check, self.login_button, self.register_button]
        root.bind("<Return>", lambda _e: self._submit("login"))

    # -- UI callbacks -----------------------------------------------------
    def _on_tls_toggle(self):
        """Enable the CA-file picker only while the TLS checkbox is ticked."""
        if self.tls_var.get():
            self.cafile_button.state(["!disabled"])
        else:
            self.cafile_button.state(["disabled"])
            self.cafile_var.set("")

    def _choose_cafile(self):
        """Open a file dialog so the user can pick the server's cert.pem."""
        path = filedialog.askopenfilename(
            title="Select CA certificate", filetypes=[("PEM certificate", "*.pem"), ("All files", "*.*")])
        if path:
            self.cafile_var.set(path)

    def _validate(self):
        """Validate the form locally before opening a socket. Return an error message or ""."""
        host = self.host_var.get().strip()
        if not host:
            return "Server IP must not be empty."
        try:
            port = int(self.port_var.get())
        except ValueError:
            return "Port must be a number."
        if not 1 <= port <= 65535:
            return "Port must be between 1 and 65535."
        if not validate_username(self.user_var.get()):
            return "Username must be 3-20 letters, digits or underscores (not \"SERVER\")."
        if not validate_password(self.pass_var.get()):
            return f"Password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters long."
        if self.tls_var.get() and not self.cafile_var.get():
            return "Please select a CA certificate file, or untick \"Use TLS\"."
        return ""

    def _set_busy(self, busy, message=""):
        """Disable/enable the form while a login attempt is in progress."""
        state = ["disabled"] if busy else ["!disabled"]
        for widget in self._inputs:
            widget.state(state)
        self.cafile_button.state(["disabled"] if busy or not self.tls_var.get() else ["!disabled"])
        self.status_var.set(message)

    def _submit(self, mode):
        """Validate the form and start a ClientConnection for "login" or "register"."""
        if self.conn is not None:
            return  # a connection attempt is already running
        error = self._validate()
        if error:
            self.status_var.set(error)
            return
        host = self.host_var.get().strip()
        port = int(self.port_var.get())
        username = self.user_var.get().strip()
        password = self.pass_var.get()
        use_tls = self.tls_var.get()
        cafile = self.cafile_var.get() or None

        self._set_busy(True, "Connecting...")
        self.event_queue = queue.Queue()
        self.conn = ClientConnection(
            host, port, username, password, mode, self.event_queue, use_tls=use_tls, cafile=cafile)
        self.conn.start()
        self._host, self._port, self._username, self._use_tls = host, port, username, use_tls
        self._poll_job = self.root.after(POLL_MS, self._poll)

    def _poll(self):
        """Read login_ok / login_fail events from the queue every POLL_MS."""
        try:
            while True:
                event = self.event_queue.get_nowait()
                if event[0] == "login_ok":
                    self._poll_job = None
                    self.on_success(self.conn, self.event_queue, self._username,
                                     event[1], self._host, self._port, self._use_tls)
                    return
                if event[0] == "login_fail":
                    self.conn = None
                    self._poll_job = None
                    self._set_busy(False, "")
                    messagebox.showerror("Login failed", format_login_error(event[1], event[2]))
                    return
        except queue.Empty:
            pass
        self._poll_job = self.root.after(POLL_MS, self._poll)

    def _on_close(self):
        """Log out cleanly if a connection attempt is in progress, then close the window."""
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
        if self.conn is not None:
            try:
                self.conn.logout()
            except Exception:  # pragma: no cover - best-effort cleanup
                log.exception("error while logging out during close")
        self.root.destroy()


class ChatWindow:
    """User list (left), conversation (center), input box with counter (bottom), status bar."""

    def __init__(self, root, conn, event_queue, username,
                 host="", port=DEFAULT_PORT, use_tls=False, initial_users=None):
        """Build the chat widgets and start polling `event_queue` for server events."""
        self.root = root
        self.conn = conn
        self.event_queue = event_queue
        initial_role = getattr(conn, "role", DEFAULT_ROLE)
        self.state = ChatState(username, role=initial_role)
        self.state.online_users = [u for u in (initial_users or []) if u != username]
        self._host, self._port, self._use_tls = host, port, use_tls
        self._text_frames = {}         # conversation key -> ttk.Frame (text + scrollbar)
        self._text_widgets = {}        # conversation key -> tk.Text
        self._msg_marks = {}           # msg_id -> tk.Text widget containing icon_<msg_id> tag
        self._poll_job = None
        self._stopped = False

        root.title(f"RelayHub — {username} ({self.state.role})")
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.rowconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)

        # Left panel: conversation list
        left = ttk.Frame(root, padding=4)
        left.grid(row=0, column=0, sticky="ns")
        self.user_list = tk.Listbox(left, width=24, exportselection=False)
        self.user_list.pack(fill="y", expand=True)
        self.user_list.bind("<<ListboxSelect>>", self._on_select_conversation)

        # Center panel: messages (one scrollable Text widget per conversation, stacked)
        center = ttk.Frame(root, padding=4)
        center.grid(row=0, column=1, sticky="nsew")
        center.rowconfigure(0, weight=1)
        center.columnconfigure(0, weight=1)
        self._text_container = center

        # Bottom input panel
        bottom = ttk.Frame(root, padding=4)
        bottom.grid(row=1, column=0, columnspan=2, sticky="we")
        bottom.columnconfigure(0, weight=1)
        self.input_var = tk.StringVar(value="")
        self.input_entry = ttk.Entry(bottom, textvariable=self.input_var)
        self.input_entry.grid(row=0, column=0, sticky="we")
        self.input_entry.bind("<KeyRelease>", self._on_input_changed)
        self.input_entry.bind("<Return>", lambda _e: self._send())
        self.counter_label = ttk.Label(bottom, text=f"0/{MAX_TEXT_CHARS}")
        self.counter_label.grid(row=0, column=1, padx=4)
        self.send_button = ttk.Button(bottom, text="Send", command=self._send)
        self.send_button.grid(row=0, column=2)

        # Status bar
        self.status_var = tk.StringVar(value="")
        self.status_bar = tk.Label(root, textvariable=self.status_var, anchor="w", bg="#2e7d32", fg="white")
        self.status_bar.grid(row=2, column=0, columnspan=2, sticky="we")

        self._get_text_widget(GENERAL)
        self._refresh_user_list()
        self._apply_role()
        self.process_events()

    # -- widget helpers ---------------------------------------------------
    def _get_text_widget(self, key):
        """Return the scrollable Text widget for conversation `key`, creating it on first use."""
        widget = self._text_widgets.get(key)
        if widget is None:
            frame = ttk.Frame(self._text_container)
            scrollbar = ttk.Scrollbar(frame, orient="vertical")
            widget = tk.Text(
                frame, state="disabled", wrap="word", yscrollcommand=scrollbar.set
            )
            scrollbar.configure(command=widget.yview)
            scrollbar.pack(side="right", fill="y")
            widget.pack(side="left", fill="both", expand=True)
            widget.tag_configure("mine", foreground="#1565c0")
            widget.tag_configure("system", foreground="gray", font=("TkDefaultFont", 9, "italic"))
            frame.grid(row=0, column=0, sticky="nsew")
            self._text_frames[key] = frame
            self._text_widgets[key] = widget
        return widget

    def _show_conversation(self, key):
        """Raise the scrollable frame for `key` to the top of the stack."""
        self._get_text_widget(key)
        self._text_frames[key].tkraise()

    def _insert_entry(self, widget, entry):
        """Write one state entry (message or system line) into `widget`."""
        widget.configure(state="normal")
        tag = "mine" if entry["mine"] else ("system" if entry["kind"] == "system" else "")
        widget.insert("end", entry["line"], (tag,) if tag else ())
        if entry["mine"]:
            suffix = " " + {"pending": PENDING_ICON, "ack": ACK_ICON, "failed": FAILED_ICON}.get(
                entry["status"], PENDING_ICON
            )
            msg_id = entry["msg_id"]
            icon_tags = ("mine", f"icon_{msg_id}") if msg_id else ("mine",)
            widget.insert("end", suffix, icon_tags)
            if msg_id:
                self._msg_marks[msg_id] = widget
        widget.insert("end", "\n")
        widget.configure(state="disabled")
        widget.see("end")

    def _update_entry_status(self, key, entry):
        """Re-render one message's icon in place after an ack/not_delivered event."""
        msg_id = entry["msg_id"]
        widget = self._msg_marks.get(msg_id)
        if widget is None:
            return
        tag_name = f"icon_{msg_id}"
        ranges = widget.tag_ranges(tag_name)
        if not ranges:
            return
        suffix = " " + {"pending": PENDING_ICON, "ack": ACK_ICON, "failed": FAILED_ICON}.get(
            entry["status"], PENDING_ICON
        )
        widget.configure(state="normal")
        widget.delete(ranges[0], ranges[1])
        widget.insert(ranges[0], suffix, ("mine", tag_name))
        widget.configure(state="disabled")

    def _redraw_conversation(self, key):
        """Fully rebuild a conversation's Text widget from the state (used after history)."""
        widget = self._get_text_widget(key)
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.configure(state="disabled")
        self._msg_marks = {k: v for k, v in self._msg_marks.items() if v is not widget}
        for entry in self.state.conversations.get(key, []):
            self._insert_entry(widget, entry)

    def _refresh_user_list(self):
        """Rebuild the left-panel Listbox from the current state."""
        selected_key = self.state.active
        self.user_list.delete(0, "end")
        for index, (key, label, unread) in enumerate(self.state.visible_rows()):
            text = f"{label} ({unread})" if unread else label
            self.user_list.insert("end", text)
            if key == selected_key:
                self.user_list.selection_set(index)
        self._show_conversation(self.state.active)

    def _on_select_conversation(self, _event):
        """Switch the active conversation when the user clicks a row."""
        selection = self.user_list.curselection()
        if not selection:
            return
        rows = self.state.visible_rows()
        index = selection[0]
        if index >= len(rows):
            return
        key = rows[index][0]
        self.state.select(key)
        self._refresh_user_list()

    def _apply_role(self):
        """Show the current role in title/status bar and lock/unlock input for viewers."""
        self.root.title(f"RelayHub — {self.state.username} ({self.state.role})")
        self._update_status_bar()
        if not self.state.can_send():
            self.input_entry.state(["disabled"])
            self.send_button.state(["disabled"])
            self.counter_label.configure(text="Read-only (viewer)", foreground="gray")
        else:
            self.input_entry.state(["!disabled"])
            self._on_input_changed(None)

    def _on_input_changed(self, _event):
        """Update the live character counter and disable Send over the limit."""
        if not self.state.can_send():
            self.send_button.state(["disabled"])
            self.counter_label.configure(text="Read-only (viewer)", foreground="gray")
            return
        length = len(self.input_var.get())
        self.counter_label.configure(text=f"{length}/{MAX_TEXT_CHARS}")
        if length > MAX_TEXT_CHARS:
            self.counter_label.configure(foreground="red")
            self.send_button.state(["disabled"])
        else:
            self.counter_label.configure(foreground="black")
            self.send_button.state(["!disabled"])

    def _update_status_bar(self):
        """Repaint the bottom status bar from the connection state (green/yellow)."""
        conn = self.state.connection
        tls_text = "On" if self._use_tls else "Off"
        if conn["state"] == "connected":
            self.status_bar.configure(bg="#2e7d32")
            self.status_var.set(
                f"Connected: {self._host}:{self._port} · User: {self.state.username} "
                f"· Role: {self.state.role} · TLS: {tls_text}")
        elif conn["state"] == "reconnecting":
            self.status_bar.configure(bg="#f9a825")
            self.status_var.set(
                f"Connection lost — reconnecting (attempt {conn['attempt']}, {conn['delay']:.0f}s)...")
        else:
            self.status_bar.configure(bg="#f9a825")
            self.status_var.set("Connection lost — reconnecting...")

    # -- sending & admin commands -------------------------------------------
    def _handle_command(self, command):
        """Run a parsed slash command (/kick or /role) for admins."""
        target_conv = self.state.active
        if command["cmd"] == "error":
            entry = self.state.add_system_line(target_conv, f"System: {command['message']}")
            self._insert_entry(self._get_text_widget(target_conv), entry)
            return
        if not self.state.is_admin():
            entry = self.state.add_system_line(
                target_conv, "System: Only admins can use /kick and /role commands.")
            self._insert_entry(self._get_text_widget(target_conv), entry)
            self.input_var.set("")
            self._on_input_changed(None)
            return
        if command["cmd"] == "kick":
            target = command["username"]
            self.conn.kick(target)
            entry = self.state.add_system_line(target_conv, f"System: Kick request sent for {target}.")
            self._insert_entry(self._get_text_widget(target_conv), entry)
        elif command["cmd"] == "role":
            target = command["username"]
            new_role = command["role"]
            try:
                self.conn.set_role(target, new_role)
            except ValueError as exc:
                entry = self.state.add_system_line(target_conv, f"System: {exc}")
                self._insert_entry(self._get_text_widget(target_conv), entry)
                return
            entry = self.state.add_system_line(
                target_conv, f"System: Role change request sent: {target} -> {new_role}.")
            self._insert_entry(self._get_text_widget(target_conv), entry)
        self.input_var.set("")
        self._on_input_changed(None)

    def _send(self):
        """Validate and send a message or admin command, then echo messages locally."""
        if not self.state.can_send():
            return
        raw = self.input_var.get()
        if len(raw) > MAX_TEXT_CHARS:
            return
        command = parse_command(raw)
        if command is not None:
            self._handle_command(command)
            return
        if not sanitize_text(raw):
            messagebox.showwarning("Empty message", "Cannot send an empty or control-characters-only message.")
            return
        receiver = self.state.active if self.state.active != GENERAL else ""
        try:
            msg_id = self.conn.send_chat(raw, receiver=receiver)
        except ProtocolError as exc:
            messagebox.showerror("Message too long", f"Message was not sent: {exc}")
            return
        key, entry = self.state.add_own_message(msg_id, raw, receiver, now_hhmmss())
        self._insert_entry(self._get_text_widget(key), entry)
        self._refresh_user_list()
        self.input_var.set("")
        self._on_input_changed(None)

    # -- event loop ----------------------------------------------------------
    def process_events(self):
        """Read all events from event_queue, update widgets, reschedule with root.after(POLL_MS)."""
        if self._stopped:
            return
        try:
            while True:
                event = self.event_queue.get_nowait()
                self.handle_event(event)
                if self._stopped:
                    return
        except queue.Empty:
            pass
        if not self._stopped:
            self._poll_job = self.root.after(POLL_MS, self.process_events)

    def handle_event(self, event):
        """Apply one event to the UI state (kept separate so it can be unit tested)."""
        if event[0] == "status" and event[1] == "KICKED":
            self._on_kicked(event[2])
            return
        result = self.state.handle_event(event)
        kind = result["type"]
        if kind == "message" and not result.get("duplicate"):
            key = result["key"]
            self._insert_entry(self._get_text_widget(key), result["entry"])
            self._refresh_user_list()
        elif kind == "history":
            keys = {key for key, _entry in result["added"]}
            for key in keys:
                self._redraw_conversation(key)
            self._refresh_user_list()
        elif kind == "role":
            self._apply_role()
            if result.get("entry") is not None:
                self._insert_entry(self._get_text_widget(self.state.active), result["entry"])
        elif kind == "users":
            self._refresh_user_list()
        elif kind in ("join", "leave"):
            self._refresh_user_list()
            self._insert_entry(self._get_text_widget(GENERAL), result["entry"])
        elif kind in ("ack", "not_delivered"):
            if result["result"] is not None:
                key, entry = result["result"]
                self._update_entry_status(key, entry)
        elif kind == "status":
            self._insert_entry(self._get_text_widget(self.state.active), result["entry"])
        elif kind in ("disconnected", "reconnecting", "reconnected"):
            self._update_status_bar()
            if kind == "reconnected" and result.get("entry") is not None:
                self._insert_entry(self._get_text_widget(GENERAL), result["entry"])

    def _on_kicked(self, text):
        """Handle KICKED (admin kick or duplicate login): show reason, then re-show the login form."""
        self._stopped = True
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        messagebox.showwarning("Disconnected", format_kicked_message(text))
        username, host, port, use_tls = self.state.username, self._host, self._port, self._use_tls
        for child in self.root.winfo_children():
            child.destroy()
        LoginWindow(self.root, _make_on_success(self.root), host=host, port=port, username=username)

    def _on_close(self):
        """Stop polling, log out cleanly, and close the window."""
        self._stopped = True
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        try:
            self.conn.logout()
        except Exception:  # pragma: no cover - best-effort cleanup
            log.exception("error while logging out during close")
        self.root.destroy()


def _make_on_success(root):
    """Return an on_success callback that replaces the login form with a ChatWindow."""
    def on_success(conn, event_queue, username, users, host, port, use_tls):
        for child in root.winfo_children():
            child.destroy()
        root.unbind("<Return>")
        ChatWindow(root, conn, event_queue, username, host=host, port=port,
                   use_tls=use_tls, initial_users=users)
    return on_success


def parse_args(argv=None):
    """Optional values used to pre-fill the login window."""
    parser = argparse.ArgumentParser(description="RelayHub chat client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--user", default="")
    return parser.parse_args(argv)


def main():
    """Parse CLI args, open the login window, and run the Tkinter main loop."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parse_args()
    root = tk.Tk()
    LoginWindow(root, _make_on_success(root), host=args.host, port=args.port, username=args.user)
    root.mainloop()


if __name__ == "__main__":
    main()

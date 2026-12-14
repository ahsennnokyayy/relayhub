"""Headless load test: N clients x M messages, records RTT and end-to-end latency to CSV.

Owner: Group 1 (Nurevşan Çiftçi & Muhammed Talha Akın) - GOREVLER.md task 1C.
Start the server with --test-mode first.

Usage:
    python tools/stress_test.py --host 127.0.0.1 --port 5000 --clients 10 --messages 100 \
        --size 200 --mode stopwait --out results/stopwait_10.csv [--db chat.db]
    Typical use (Phase 1 section 3.1.4: 50 clients, 5 messages/s in total):
    python tools/stress_test.py --clients 50 --messages 6 --size 100 --interval 10 \
        --out results/typical_50.csv [--db chat.db]

RTT CSV (--out): client, msg_id, packet_bytes, t_send, t_ack, rtt_ms
    One row per ACKed message; losses are reported in the summary. t_send is seconds since all
    clients were released together; t_ack = t_send + rtt_ms / 1000.
    rtt_ms comes from ClientConnection.rtt_log (send to ACK, includes the server's SQLite write).
    packet_bytes is the encoded MSG_BROADCAST line, measured when the message is sent.
    A retransmitted message (GOREVLER 3B) has an empty rtt_ms and t_ack is the time its "ack"
    event was read: it counts in throughput but not in the RTT statistics.
    Throughput = all ACKed bytes x 8 / (last t_ack - first t_send).
End-to-end CSV (<out>_e2e.csv): sender, receiver, msg_id, t_send, t_recv, latency_ms
    One row per broadcast copy, from the send_chat call to the moment the receiving client reads
    the message from its event queue (Phase 1 section 3.1.4, without the GUI polling step).
    All clients run in this process and share one perf_counter clock, so no clock skew applies.
Login time (summary only): from starting the connection to the "login_ok" event of the
    successful attempt: TCP connect, LOGIN packet, the server's PBKDF2 password hash and its
    database read/write. TLS is not used and the history sent after LOGIN_OK is not included.
    All clients log in at the same time; "register" on a new database, "login" after that.
    On an existing database every client first tries "register", which the server also hashes
    before it answers USER_EXISTS, so with many clients the login times include that extra load.
tools/plot_results.py expects the experiment file names listed in its docstring.
"""

import argparse
import csv
import logging
import math
import os
import queue
import random
import sys
import threading
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client_net import ClientConnection  # noqa: E402
from protocol import (  # noqa: E402
    ACK_TIMEOUT_SEC, DEFAULT_PORT, LOGIN_TIMEOUT_SEC, MAX_CLIENTS, MAX_RETRIES,
    MAX_TEXT_CHARS, encode_packet, make_packet,
)

log = logging.getLogger(__name__)

MODE_STOPWAIT = "stopwait"
MODE_PIPELINE = "pipeline"
MODES = (MODE_STOPWAIT, MODE_PIPELINE)

USER_PREFIX = "stress_"
DEFAULT_CLIENTS = 10
DEFAULT_MESSAGES = 100
DEFAULT_SIZE = 200
DEFAULT_INTERVAL_SEC = 0.0  # 0: each client sends as fast as the mode allows

MS_PER_SEC = 1000.0
BITS_PER_BYTE = 8
BITS_PER_KILOBIT = 1_000
BITS_PER_MEGABIT = 1_000_000
P95_FRACTION = 0.95

# Login includes one PBKDF2 hash on the server; allow three login timeouts under load.
LOGIN_WAIT_SEC = 3 * LOGIN_TIMEOUT_SEC
# The client retries MAX_RETRIES times, ACK_TIMEOUT_SEC apart, before "not_delivered"; add slack.
ACK_WAIT_SEC = (MAX_RETRIES + 2) * ACK_TIMEOUT_SEC
EVENT_POLL_SEC = 0.5
# After the last ACK, broadcast copies may still be on the way; wait this long without events.
QUIET_SEC = 2.0
# SERVER_FULL can be a short race while the server closes the previous attempt's socket.
LOGIN_RETRY_DELAY_SEC = 1.0

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
LOGIN_FATAL_CODES = ("SERVER_FULL", "TOO_MANY_FROM_IP", "LOGIN_TIMEOUT")
CSV_HEADER = ("client", "msg_id", "packet_bytes", "t_send", "t_ack", "rtt_ms")
E2E_HEADER = ("sender", "receiver", "msg_id", "t_send", "t_recv", "latency_ms")
E2E_SUFFIX = "_e2e"
CSV_FLOAT_DIGITS = {3: 6, 4: 6, 5: 3}  # column index -> decimals (times in s, latency in ms)


class ClientRun:
    """Hold the send times, RTT log, receive times and status counts of one stress client."""

    def __init__(self, username):
        """Create empty per-client run state for one stress user."""
        self.username = username
        self.conn = None
        self.events = None  # event_queue of conn
        self.logged_in = False
        self.login_ms = None  # connection start to "login_ok" of the successful attempt
        self.login_mode = ""  # "register" or "login", the mode that succeeded
        self.error = ""
        self.sent = {}  # msg_id -> perf_counter() just before send_chat
        self.sizes = {}  # msg_id -> encoded packet size in bytes, measured at send time
        self.acked = {}  # msg_id -> perf_counter() when its "ack" event was read
        self.received = []  # (msg_id, perf_counter()) for chat messages from other clients
        self.rtt_log = []  # copy of ClientConnection.rtt_log after logout
        self.undelivered = 0  # "not_delivered" events (retries exhausted)
        self.retransmitted = 0  # ACKed messages without a first-send RTT (retransmitted)
        self.kicked = False
        self.disconnects = 0  # "disconnected" events after login
        self.status_counts = Counter()  # STATUS codes after login (RATE_LIMIT, KICKED ...)


class Countdown:
    """Set `done` once every client has finished its sending phase."""

    def __init__(self, count):
        """Start the countdown at `count` clients."""
        self._count = count
        self._lock = threading.Lock()
        self.done = threading.Event()
        if count <= 0:
            self.done.set()

    def count_down(self):
        """Mark one client as finished."""
        with self._lock:
            self._count -= 1
            if self._count <= 0:
                self.done.set()


def make_username(index):
    """Return stress_01, stress_02, ... for a 1-based client index."""
    return f"{USER_PREFIX}{index:02d}"


def make_password(username):
    """Return the fixed test password of a stress user (not a real credential)."""
    return f"{username}_pw"


def build_text(username, seq, size):
    """Return a message of exactly `size` characters that starts with a readable tag."""
    return f"{username}:{seq:06d}:".ljust(size, "x")[:size]


def packet_size(username, text, msg_id):
    """Return the size in bytes of the encoded MSG_BROADCAST line that carries `text`."""
    return len(encode_packet(make_packet("MSG_BROADCAST", sender=username, payload=text,
                                         msg_id=msg_id)))


def e2e_path(out):
    """Return the end-to-end CSV path that belongs to the RTT CSV path `out`."""
    root, ext = os.path.splitext(out)
    return f"{root}{E2E_SUFFIX}{ext or '.csv'}"


def percentile(values, fraction):
    """Return the nearest-rank percentile (fraction in 0..1) of a non-empty list."""
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def describe(values):
    """Return (mean, p95, max) of a list, or (None, None, None) when it is empty."""
    if not values:
        return None, None, None
    return sum(values) / len(values), percentile(values, P95_FRACTION), max(values)


def rdt_metrics(packet_bytes, rtt_ms, link_bps):
    """Return (D_trans in ms, U_sender) for stop-and-wait: U = D_trans / (RTT + D_trans)."""
    d_trans_ms = packet_bytes * BITS_PER_BYTE / link_bps * MS_PER_SEC
    return d_trans_ms, d_trans_ms / (rtt_ms + d_trans_ms)


def wait_login(events, timeout, stop):
    """Wait for the login result; return ("ok",), ("fail", code, text) or ("timeout",)."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or stop.is_set():
            return ("timeout",)
        try:
            event = events.get(timeout=min(remaining, EVENT_POLL_SEC))
        except queue.Empty:
            continue
        if event[0] == "login_ok":
            return ("ok",)
        if event[0] == "login_fail":
            return ("fail", event[1], event[2] if len(event) > 2 else "")
        if event[0] == "status" and len(event) > 1 and event[1] in LOGIN_FATAL_CODES:
            return ("fail", event[1], "")


def stop_quietly(conn):
    """Log out a connection and ignore errors (it may already be closed)."""
    try:
        conn.logout()
    except Exception:  # noqa: BLE001 - shutdown must never raise
        log.debug("logout failed", exc_info=True)


def try_login(run, cfg, mode, stop):
    """Open one connection in the given mode; keep it on success and return the outcome."""
    password = make_password(run.username)
    for attempt in range(MAX_RETRIES + 1):
        events = queue.Queue()
        conn = ClientConnection(cfg.host, cfg.port, run.username, password, mode, events)
        t_start = time.perf_counter()
        conn.start()
        outcome = wait_login(events, LOGIN_WAIT_SEC, stop)
        if outcome[0] == "ok":
            run.login_mode = mode
            run.login_ms = (time.perf_counter() - t_start) * MS_PER_SEC
            run.conn, run.events, run.logged_in = conn, events, True
            return outcome
        stop_quietly(conn)
        if outcome[0] != "fail" or outcome[1] != "SERVER_FULL" or attempt == MAX_RETRIES:
            return outcome
        time.sleep(LOGIN_RETRY_DELAY_SEC * (attempt + 1))
    return outcome


def login_client(run, cfg, stop):
    """Register the stress user, or log in if it already exists, and set run.logged_in."""
    outcome = try_login(run, cfg, "register", stop)
    if outcome[0] == "fail" and outcome[1] == "USER_EXISTS":
        outcome = try_login(run, cfg, "login", stop)
    if outcome[0] == "fail":
        run.error = f"{outcome[1]} {outcome[2]}".strip()
    elif outcome[0] == "timeout":
        run.error = "NO_LOGIN_REPLY"


def handle_event(run, event, pending):
    """Record one event; remove its msg_id from `pending` on "ack" or "not_delivered"."""
    kind = event[0]
    if kind == "message" and len(event) > 1 and isinstance(event[1], dict):
        run.received.append((event[1].get("msg_id", ""), time.perf_counter()))
    elif kind == "ack" and len(event) > 1:
        # A late ACK after the wait still counts as delivered.
        run.acked.setdefault(event[1], time.perf_counter())
    elif kind == "not_delivered" and len(event) > 1 and event[1] in pending:
        run.undelivered += 1
    elif kind == "status" and len(event) > 1:
        run.status_counts[event[1]] += 1
        run.kicked = run.kicked or event[1] == "KICKED"
    elif kind == "disconnected":
        run.disconnects += 1
    if kind in ("ack", "not_delivered") and len(event) > 1 and event[1] in pending:
        pending.discard(event[1])
        return True
    return False


def collect_acks(run, pending, stop):
    """Read events until every msg_id in `pending` is ACKed, undelivered or timed out."""
    deadline = time.monotonic() + ACK_WAIT_SEC
    while pending and not stop.is_set() and not run.kicked:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            pending.clear()
            return
        try:
            event = run.events.get(timeout=min(remaining, EVENT_POLL_SEC))
        except queue.Empty:
            continue
        if handle_event(run, event, pending):
            deadline = time.monotonic() + ACK_WAIT_SEC


def drain_nowait(run, pending):
    """Handle every event that is already queued, without blocking."""
    while True:
        try:
            event = run.events.get_nowait()
        except queue.Empty:
            return
        handle_event(run, event, pending)


def wait_until(run, target, pending, stop):
    """Handle incoming events until perf_counter() reaches `target` (used by --interval)."""
    while not stop.is_set() and not run.kicked:
        remaining = target - time.perf_counter()
        if remaining <= 0:
            return
        try:
            event = run.events.get(timeout=min(remaining, EVENT_POLL_SEC))
        except queue.Empty:
            continue
        handle_event(run, event, pending)


def send_messages(run, cfg, stop):
    """Send cfg.messages chat messages; stopwait waits for each ACK, pipeline does not.

    With cfg.interval > 0 the first message is sent at a random moment within the first
    interval, so the clients do not all send together, and each next one cfg.interval later.
    If a late ACK delays a send, the following one is still cfg.interval after it (no burst).
    """
    pending = set()
    next_send = None
    if cfg.interval:
        next_send = time.perf_counter() + random.uniform(0.0, cfg.interval)
    for seq in range(cfg.messages):
        if stop.is_set() or run.kicked:
            break
        if next_send is not None:
            wait_until(run, next_send, pending, stop)
            if stop.is_set() or run.kicked:
                break
        text = build_text(run.username, seq, cfg.size)
        t_send = time.perf_counter()
        msg_id = run.conn.send_chat(text)
        run.sent[msg_id] = t_send
        run.sizes[msg_id] = packet_size(run.username, text, msg_id)
        pending.add(msg_id)
        if next_send is not None:
            next_send = max(next_send, t_send) + cfg.interval
        if cfg.mode == MODE_STOPWAIT:
            collect_acks(run, pending, stop)
        else:
            drain_nowait(run, pending)
    collect_acks(run, pending, stop)
    if run.kicked:
        run.error = "KICKED"


def drain_until_done(run, finished, stop):
    """Keep reading events until every client has finished, then until the queue goes quiet."""
    pending = set()
    while not finished.done.is_set() and not stop.is_set():
        try:
            handle_event(run, run.events.get(timeout=EVENT_POLL_SEC), pending)
        except queue.Empty:
            continue
    deadline = time.monotonic() + ACK_WAIT_SEC
    while time.monotonic() < deadline and not stop.is_set():
        try:
            handle_event(run, run.events.get(timeout=QUIET_SEC), pending)
        except queue.Empty:
            return


def client_worker(run, cfg, barrier, finished, stop):
    """Log in, wait at the start barrier, send, wait for all clients, then log out."""
    try:
        login_client(run, cfg, stop)
    except Exception as exc:  # noqa: BLE001 - one bad client must not stop the test
        log.exception("client %s failed during login", run.username)
        run.error = type(exc).__name__
    try:
        barrier.wait()
    except threading.BrokenBarrierError:
        log.error("start barrier broken; %s sends nothing", run.username)
        run.logged_in = False
    try:
        if run.logged_in:
            send_messages(run, cfg, stop)
    except Exception as exc:  # noqa: BLE001
        log.exception("client %s failed while sending", run.username)
        run.error = type(exc).__name__
    finally:
        finished.count_down()
    if run.conn is None:
        return
    try:
        # Staying connected until everyone is done keeps receiving broadcasts for the
        # end-to-end CSV and avoids LEAVE traffic while other clients are still measuring.
        drain_until_done(run, finished, stop)
    except Exception:  # noqa: BLE001
        log.exception("client %s failed while waiting for the others", run.username)
    finally:
        stop_quietly(run.conn)
        run.rtt_log = list(run.conn.rtt_log)


def run_clients(cfg):
    """Run all clients to completion and return (runs, t0) with t0 the common start time."""
    runs = [ClientRun(make_username(i)) for i in range(1, cfg.clients + 1)]
    stop = threading.Event()
    finished = Countdown(cfg.clients)
    start = {}

    def release():
        """Record the common start time once the last client reaches the barrier."""
        start["t0"] = time.perf_counter()

    barrier = threading.Barrier(cfg.clients, action=release,
                                timeout=2 * LOGIN_WAIT_SEC + ACK_TIMEOUT_SEC)
    threads = [threading.Thread(target=client_worker, args=(r, cfg, barrier, finished, stop),
                                name=r.username, daemon=True) for r in runs]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    except KeyboardInterrupt:
        log.warning("interrupted; stopping clients")
        stop.set()
        barrier.abort()
        deadline = time.monotonic() + ACK_TIMEOUT_SEC
        for thread in threads:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
    return runs, start.get("t0", time.perf_counter())


def valid_rtt(value):
    """Return True if an rtt_log RTT value is a finite, non-negative number."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def build_rows(runs, t0):
    """Return one RTT CSV row per ACKed message by send time; rtt_ms None if retransmitted.

    ClientConnection.rtt_log holds only first-send RTTs (GOREVLER 3B), so an ACKed message
    without an entry was retransmitted. Its size comes from run.sizes.
    """
    rows = []
    for run in runs:
        sent, acked, sizes = dict(run.sent), dict(run.acked), dict(run.sizes)
        first_rtt = {}  # msg_id -> (packet_bytes, rtt_ms) of the first send
        invalid = set()  # msg_ids whose rtt_log entry has an unusable RTT
        repeated = 0
        run.retransmitted = 0
        for entry in list(run.rtt_log):
            if len(entry) < 3 or entry[0] not in sent:
                continue
            msg_id, packet_bytes, rtt_ms = entry[:3]
            if not valid_rtt(rtt_ms):
                invalid.add(msg_id)
            elif msg_id in first_rtt:
                repeated += 1
            else:
                first_rtt[msg_id] = (packet_bytes, rtt_ms)
        for msg_id, t_ack_abs in acked.items():
            if msg_id not in sent:
                continue
            t_send = sent[msg_id] - t0
            if msg_id in first_rtt:
                packet_bytes, rtt_ms = first_rtt[msg_id]
                rows.append((run.username, msg_id, packet_bytes, t_send,
                             t_send + rtt_ms / MS_PER_SEC, rtt_ms))
            elif msg_id in sizes:
                if msg_id not in invalid:
                    run.retransmitted += 1
                rows.append((run.username, msg_id, sizes[msg_id], t_send, t_ack_abs - t0, None))
            else:
                log.warning("client %s: ACKed %s has no recorded size", run.username, msg_id)
        if repeated:
            log.warning("client %s: %d repeated rtt_log entries ignored", run.username, repeated)
        if invalid:
            log.warning("client %s: %d rtt_log entries with an invalid RTT ignored",
                        run.username, len(invalid))
    rows.sort(key=lambda row: row[3])
    return rows


def build_e2e_rows(runs, t0):
    """Match received chat messages with their send times and return end-to-end CSV rows."""
    senders = {msg_id: (run.username, t_send)
               for run in runs for msg_id, t_send in list(run.sent.items())}
    rows = []
    for run in runs:
        seen = set()
        for msg_id, t_recv in list(run.received):
            origin = senders.get(msg_id)
            if origin is None or origin[0] == run.username or msg_id in seen:
                continue
            seen.add(msg_id)
            sender, t_send = origin
            rows.append((sender, run.username, msg_id, t_send - t0, t_recv - t0,
                         (t_recv - t_send) * MS_PER_SEC))
    rows.sort(key=lambda row: row[3])
    return rows


def write_csv(path, header, rows, float_digits):
    """Write a CSV file (folder created if needed); floats use given precisions, None is empty."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow(["" if value is None
                             else f"{value:.{float_digits[i]}f}" if i in float_digits else value
                             for i, value in enumerate(row)])


def summarize(runs, rows, e2e_rows, wall_sec):
    """Return summary statistics; ACKs come from "ack" events, bytes and RTTs from the rows."""
    sent = sum(len(r.sent) for r in runs)
    acked = sum(len(set(r.acked) & set(r.sent)) for r in runs)
    rtts = [row[5] for row in rows if row[5] is not None]
    rtt = describe(rtts)
    e2e = describe([row[5] for row in e2e_rows])
    login_times = [r.login_ms for r in runs if r.login_ms is not None]
    login = describe(login_times)
    summary = {"sent": sent, "acked": acked, "lost": sent - acked, "rtt_samples": len(rtts),
               "wall_sec": wall_sec,
               "mean_rtt": rtt[0], "p95_rtt": rtt[1], "max_rtt": rtt[2],
               "mean_e2e": e2e[0], "p95_e2e": e2e[1], "max_e2e": e2e[2],
               "login_samples": len(login_times),
               "mean_login": login[0], "p95_login": login[1], "max_login": login[2],
               "deliveries": len(e2e_rows), "elapsed_sec": 0.0, "throughput_bps": 0.0,
               "acked_bytes": 0, "mean_packet_bytes": 0.0}
    if rows:
        # GOREVLER 1D: every ACKed message counts, retransmitted ones included.
        acked_bytes = sum(row[2] for row in rows)
        elapsed = max(row[4] for row in rows) - min(row[3] for row in rows)
        summary.update(
            elapsed_sec=elapsed, acked_bytes=acked_bytes, mean_packet_bytes=acked_bytes / len(rows),
            throughput_bps=acked_bytes * BITS_PER_BYTE / elapsed if elapsed > 0 else 0.0)
    return summary


def count_db_messages(db_path):
    """Return count_messages() of the database file, or None if it cannot be read."""
    if not os.path.isfile(db_path):
        log.error("database file not found: %s", db_path)
        return None
    try:
        from database import Database  # imported here: only needed with --db
        db = Database(db_path)
        try:
            return db.count_messages()
        finally:
            db.close()
    except Exception:  # noqa: BLE001 - R1 check is optional, report instead of crashing
        log.exception("could not read message count from %s", db_path)
        return None


def log_summary(cfg, runs, summary, link_bps):
    """Log totals, login time, RTT and end-to-end statistics, throughput and RDT 3.0 values."""
    logged_in = sum(r.logged_in for r in runs)
    log.info("---- stress test summary (%s, %d clients x %d messages, %d chars) ----",
             cfg.mode, cfg.clients, cfg.messages, cfg.size)
    if cfg.interval:
        log.info("sending schedule  : 1 message per client every %g s (%.2f messages/s offered "
                 "by %d clients)", cfg.interval, cfg.clients / cfg.interval, cfg.clients)
    log.info("clients logged in : %d / %d", logged_in, cfg.clients)
    if summary["mean_login"] is not None:
        modes = "/".join(sorted({r.login_mode for r in runs
                                 if r.login_ms is not None and r.login_mode}))
        log.info("login time m/p95/max: %.2f / %.2f / %.2f ms (%d clients, %s)",
                 summary["mean_login"], summary["p95_login"], summary["max_login"],
                 summary["login_samples"], modes)
    log.info("messages sent     : %d", summary["sent"])
    log.info("ACKs received     : %d", summary["acked"])
    undelivered = sum(r.undelivered for r in runs)
    log.info("lost              : %d (not delivered: %d, no answer: %d)", summary["lost"],
             undelivered, summary["lost"] - undelivered)
    if summary["mean_rtt"] is not None:
        log.info("RTT mean/p95/max  : %.2f / %.2f / %.2f ms (%d samples)", summary["mean_rtt"],
                 summary["p95_rtt"], summary["max_rtt"], summary["rtt_samples"])
    retransmitted = sum(r.retransmitted for r in runs)
    if retransmitted:
        log.warning("retransmitted     : %d ACKed (in throughput, not in RTT)", retransmitted)
    disconnects = sum(r.disconnects for r in runs)
    if disconnects:
        log.warning("disconnects       : %d (client_net reconnected and resent)", disconnects)
    expected_copies = summary["acked"] * max(logged_in - 1, 0)
    log.info("broadcast copies  : %d / %d received", summary["deliveries"], expected_copies)
    if summary["mean_e2e"] is not None:
        log.info("end-to-end m/p95/max: %.2f / %.2f / %.2f ms", summary["mean_e2e"],
                 summary["p95_e2e"], summary["max_e2e"])
    log.info("total time        : %.3f s first send to last ACK, %.3f s wall",
             summary["elapsed_sec"], summary["wall_sec"])
    if cfg.interval:
        # Paced sending: this is the offered load, not the capacity measured in E1-E4.
        log.info("throughput        : %.3f kbit/s offered load (%d ACKed bytes)",
                 summary["throughput_bps"] / BITS_PER_KILOBIT, summary["acked_bytes"])
    else:
        log.info("throughput        : %.3f Mbit/s (%d ACKed bytes)",
                 summary["throughput_bps"] / BITS_PER_MEGABIT, summary["acked_bytes"])
    statuses = sum((r.status_counts for r in runs), Counter())
    if statuses:
        log.warning("server STATUS codes after login: %s", dict(statuses))
    # U_sender assumes back-to-back stop-and-wait sending, so it is left out with --interval.
    if (link_bps and cfg.mode == MODE_STOPWAIT and not cfg.interval
            and summary["mean_rtt"] is not None):
        d_trans_ms, u_sender = rdt_metrics(summary["mean_packet_bytes"], summary["mean_rtt"],
                                           link_bps)
        log.info("RDT 3.0 (R = %.1f Mbit/s): D_trans = %.4f ms, U_sender = %.6f",
                 link_bps / BITS_PER_MEGABIT, d_trans_ms, u_sender)
    for run in runs:
        if run.error:
            log.error("client %s error: %s", run.username, run.error)


def parse_args(argv=None):
    """Parse the command line (see the module docstring for an example)."""
    parser = argparse.ArgumentParser(description="RelayHub headless stress test")
    parser.add_argument("--host", default="127.0.0.1", help="server address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="server port")
    parser.add_argument("--clients", type=int, default=DEFAULT_CLIENTS, help="virtual clients")
    parser.add_argument("--messages", type=int, default=DEFAULT_MESSAGES,
                        help="messages per client")
    parser.add_argument("--size", type=int, default=DEFAULT_SIZE,
                        help="message text length in characters")
    parser.add_argument("--mode", choices=MODES, default=MODE_STOPWAIT,
                        help="stopwait waits for each ACK; pipeline sends without waiting")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_SEC,
                        help="seconds between the messages of one client (0 = no pause); "
                             "each client starts at a random moment within the first interval")
    parser.add_argument("--out", required=True,
                        help="RTT CSV path; the end-to-end CSV is written next to it")
    parser.add_argument("--db", default=None,
                        help="chat.db of a server on this computer; checks R1 (new rows = "
                             "clients x messages)")
    parser.add_argument("--link-mbps", type=float, default=None,
                        help="link speed R in Mbit/s; adds D_trans and U_sender in stopwait mode "
                             "without --interval")
    parser.add_argument("--log-level", type=str.upper, default="INFO", choices=LOG_LEVELS,
                        help="logging level")
    args = parser.parse_args(argv)
    if args.clients < 1 or args.messages < 1:
        parser.error("--clients and --messages must be at least 1")
    if not 1 <= args.size <= MAX_TEXT_CHARS:
        parser.error(f"--size must be between 1 and {MAX_TEXT_CHARS}")
    if args.link_mbps is not None and not (math.isfinite(args.link_mbps) and args.link_mbps > 0):
        parser.error("--link-mbps must be a positive number")
    if not (math.isfinite(args.interval) and args.interval >= 0):
        parser.error("--interval must be zero or a positive number")
    return args


def main(argv=None):
    """Run the stress test; return 0 if every client sent all messages without loss and R1 holds."""
    cfg = parse_args(argv)
    logging.basicConfig(level=cfg.log_level, format="%(asctime)s %(levelname)s %(message)s")
    if cfg.clients > MAX_CLIENTS:
        log.warning("%d clients exceed the server limit of %d (SERVER_FULL expected)",
                    cfg.clients, MAX_CLIENTS)
    db_before = count_db_messages(cfg.db) if cfg.db else None
    if cfg.db and db_before is None:
        return 1

    wall_start = time.perf_counter()
    runs, t0 = run_clients(cfg)
    wall_sec = time.perf_counter() - wall_start

    rows = build_rows(runs, t0)
    e2e_rows = build_e2e_rows(runs, t0)
    write_csv(cfg.out, CSV_HEADER, rows, CSV_FLOAT_DIGITS)
    write_csv(e2e_path(cfg.out), E2E_HEADER, e2e_rows, CSV_FLOAT_DIGITS)
    summary = summarize(runs, rows, e2e_rows, wall_sec)
    link_bps = cfg.link_mbps * BITS_PER_MEGABIT if cfg.link_mbps else None
    log_summary(cfg, runs, summary, link_bps)
    log.info("CSV written: %s (%d rows), %s (%d rows)", cfg.out, len(rows),
             e2e_path(cfg.out), len(e2e_rows))

    expected = cfg.clients * cfg.messages
    ok = (summary["sent"] == expected and summary["lost"] == 0
          and all(r.logged_in and not r.error for r in runs))
    if cfg.db:
        db_after = count_db_messages(cfg.db)
        if db_after is None:
            ok = False
        else:
            stored = db_after - db_before
            verdict = "PASS" if stored == expected else "FAIL"
            log.info("R1 (no message lost): %d / %d new rows in %s -> %s (table total %d)",
                     stored, expected, cfg.db, verdict, db_after)
            ok = ok and stored == expected
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

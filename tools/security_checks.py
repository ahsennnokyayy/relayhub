"""Scripted verification of security requirements S3-S7 against a running server.

Owner: Group 2 (Zeynep Selin Buyruk & Damla Demirbilek) - GOREVLER.md task 2D.
S3 lockout, S4 SQL fragments, S5 fuzz/oversized/flood, S6 forged sender,
S7 role-based access control (viewer / user / admin).

Everything is sent over a raw socket, so the server sees exactly the bytes a
hostile client would send. Start the server WITHOUT --test-mode (the rate
limiter must be on for S5). For S7 start it with --admin sec_admin (or the
name given with --admin here).

Usage:
    python tools/security_checks.py --host 127.0.0.1 --check all --db chat.db
    python tools/security_checks.py --check all --log-file results/security_checks.log
    python tools/security_checks.py --host 192.168.1.20 --check s5
    python tools/security_checks.py --check s6 --db chat.db
    python tools/security_checks.py --tls --cafile cert.pem --check all
"""

import argparse
import json
import logging
import os
import socket
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol import (  # noqa: E402
    ACK_TIMEOUT_SEC,
    DEFAULT_PORT,
    FORBIDDEN,
    MAX_FAILED_LOGINS,
    MAX_LINE_BYTES,
    MAX_TEXT_CHARS,
    RATE_LIMIT_PER_SEC,
    RECV_BUFSIZE,
    ROLE_CHANGED,
    ProtocolError,
    decode_line,
    encode_packet,
    make_packet,
    new_msg_id,
)

log = logging.getLogger("security_checks")

READ_TIMEOUT_SEC = ACK_TIMEOUT_SEC          # how long we wait for an answer
FLOOD_SECONDS = 1                           # flood is spread over this many seconds
FLOOD_MESSAGES = RATE_LIMIT_PER_SEC * 10    # 50 messages per second
DEFAULT_PASSWORD = "check-pass-123"         # test accounts only
SQL_FRAGMENTS = [
    "'; DROP TABLE users;--",
    "' OR '1'='1",
    "Robert'); DROP TABLE messages;--",
]


class RawClient:
    """Minimal line-based client on a raw socket (no client_net, no retries)."""

    def __init__(self, host, port, ssl_context=None):
        """Open a TCP (optionally TLS) connection to the server."""
        sock = socket.create_connection((host, port), timeout=READ_TIMEOUT_SEC)
        if ssl_context is not None:
            sock = ssl_context.wrap_socket(sock, server_hostname=host)
        self.sock = sock
        self.buf = b""
        self.closed = False

    def send_raw(self, data):
        """Send bytes exactly as given; return False if the server closed the socket."""
        try:
            self.sock.sendall(data)
            return True
        except OSError:
            self.closed = True
            return False

    def send(self, pkt):
        """Encode and send one packet."""
        return self.send_raw(encode_packet(pkt))

    def read_packets(self, timeout=READ_TIMEOUT_SEC, until=None):
        """Read packets for up to `timeout` seconds.

        Stops early when `until(pkt)` returns True. Sets self.closed if the
        server closes the connection.
        """
        packets = []
        deadline = time.time() + timeout
        while time.time() < deadline and not self.closed:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if not line.strip():
                    continue
                try:
                    pkt = decode_line(line)
                except ProtocolError as exc:
                    log.warning("Server sent an unreadable line: %s", exc.code)
                    continue
                packets.append(pkt)
                if until is not None and until(pkt):
                    return packets
            self.sock.settimeout(max(deadline - time.time(), 0.01))
            try:
                data = self.sock.recv(RECV_BUFSIZE)
            except socket.timeout:
                break
            except OSError:
                self.closed = True
                break
            if not data:
                self.closed = True
                break
            self.buf += data
        return packets

    def close(self):
        """Close the socket, ignoring errors."""
        try:
            self.sock.close()
        except OSError:
            pass


def status_codes(packets):
    """Return the STATUS codes found in a list of packets."""
    return [p["payload"].get("code") for p in packets
            if p.get("type") == "STATUS" and isinstance(p.get("payload"), dict)]


def is_status(*codes):
    """Return a predicate that matches a STATUS packet with one of `codes`."""
    return lambda p: p.get("type") == "STATUS" and isinstance(p.get("payload"), dict) \
        and p["payload"].get("code") in codes


def login(args, username):
    """Connect and log in as `username` (registers the account on first run)."""
    for mode in ("register", "login"):
        client = RawClient(args.host, args.port, args.ssl_context)
        client.send(make_packet("LOGIN", payload={
            "username": username, "password": args.password, "mode": mode}))
        codes = status_codes(client.read_packets(
            until=is_status("LOGIN_OK", "LOGIN_FAIL", "LOCKED", "USER_EXISTS", "INVALID_INPUT")))
        if "LOGIN_OK" in codes:
            client.read_packets(timeout=ACK_TIMEOUT_SEC / 5)   # drain HISTORY / USER_LIST
            return client
        client.close()
        if "USER_EXISTS" not in codes:
            raise RuntimeError(f"login as {username} failed: {codes}")
    raise RuntimeError(f"login as {username} failed")


def is_alive(client):
    """Send PING and return True if PONG comes back on the same connection."""
    if not client.send(make_packet("PING")):
        return False
    return any(p.get("type") == "PONG"
               for p in client.read_packets(until=lambda p: p.get("type") == "PONG"))


def server_alive(args):
    """Open a fresh connection and check that the server still answers PING."""
    try:
        client = RawClient(args.host, args.port, args.ssl_context)
    except OSError as exc:
        log.error("Server unreachable: %s", exc)
        return False
    try:
        return is_alive(client)
    finally:
        client.close()


def chat(text, receiver="", sender=""):
    """Build a chat packet with a fresh msg_id."""
    kind = "MSG_PRIVATE" if receiver else "MSG_BROADCAST"
    return make_packet(kind, sender=sender, receiver=receiver, payload=text, msg_id=new_msg_id())


def padded_line(total_bytes):
    """Return a JSON chat line (without newline) of exactly `total_bytes` bytes."""
    pkt = chat("")
    base = len(encode_packet(pkt)) - 1
    pkt["payload"] = "a" * (total_bytes - base)
    return json.dumps(pkt, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# ---------------------------------------------------------------- S3
def login_code(args, username, password, mode="login"):
    """Send one LOGIN on a fresh connection and return the STATUS code."""
    client = RawClient(args.host, args.port, args.ssl_context)
    try:
        client.send(make_packet("LOGIN", payload={
            "username": username, "password": password, "mode": mode}))
        codes = status_codes(client.read_packets(
            until=is_status("LOGIN_OK", "LOGIN_FAIL", "LOCKED", "USER_EXISTS", "INVALID_INPUT")))
    finally:
        client.close()
    return codes[0] if codes else None


def check_s3(args):
    """S3: after MAX_FAILED_LOGINS wrong passwords the account is locked."""
    username = f"sec_lock_{new_msg_id()[:6]}"      # fresh account, earlier runs may still be locked
    if login_code(args, username, args.password, "register") != "LOGIN_OK":
        raise RuntimeError(f"could not register {username}")

    codes = [login_code(args, username, "wrong-" + args.password)
             for _ in range(MAX_FAILED_LOGINS + 1)]
    for i, code in enumerate(codes, 1):
        log.info("S3 wrong password %d -> %s", i, code)
    correct = login_code(args, username, args.password)
    log.info("S3 correct password right after -> %s", correct)

    expected = ["LOGIN_FAIL"] * (MAX_FAILED_LOGINS - 1) + ["LOCKED"] * 2
    return [
        ("S3 lock after wrong passwords", codes == expected),
        ("S3 correct password still locked", correct == "LOCKED"),
    ]


# ---------------------------------------------------------------- S4
def check_s4(args):
    """S4: SQL fragments in messages are stored as plain text and break nothing."""
    sender = login(args, args.user)
    observer = login(args, args.observer)
    results = []

    for text in SQL_FRAGMENTS:
        pkt = chat(text)
        sender.send(pkt)
        acked = any(p.get("type") == "ACK" for p in sender.read_packets(
            until=lambda p: p.get("type") == "ACK" and p.get("msg_id") == pkt["msg_id"]))
        got = [p for p in observer.read_packets(until=lambda p: p.get("msg_id") == pkt["msg_id"])
               if p.get("msg_id") == pkt["msg_id"]]
        seen = got[0].get("payload") if got else None
        ok = acked and seen == text
        if args.db:
            stored = stored_payload(args.db, pkt["msg_id"])
            log.info("S4 %r: database payload = %r", text, stored)
            ok = ok and stored == text
        log.info("S4 %r: ACK: %s, receiver saw %r", text, acked, seen)
        results.append((f"S4 {text}", ok))

    sender.close()
    observer.close()

    # The users table must still be there: a new login has to work.
    relogin = login_code(args, args.user, args.password)
    tables_ok = relogin == "LOGIN_OK"
    if args.db:
        tables = existing_tables(args.db)
        log.info("S4 tables in chat.db: %s", sorted(tables))
        tables_ok = tables_ok and {"users", "messages"} <= tables
    log.info("S4 login after the attack -> %s", relogin)
    results.append(("S4 tables intact", tables_ok))
    return results

# ---------------------------------------------------------------- S5
def check_s5(args):
    """S5: malformed input, oversized lines and flooding must not crash the server."""
    results = []
    client = login(args, args.user)

    bad_inputs = [
        ("random bytes", os.urandom(RECV_BUFSIZE // 16).replace(b"\n", b"") + b"\n"),
        ("broken JSON", b'{"type":"MSG_BROADCAST","payload":\n'),
        ("JSON that is not an object", b"[1,2,3]\n"),
        ("missing fields", b'{"type":"MSG_BROADCAST","payload":"hi"}\n'),
        ("unknown type", encode_packet(make_packet("SHUTDOWN"))),
        ("text of MAX_TEXT_CHARS + 1", encode_packet(chat("a" * (MAX_TEXT_CHARS + 1)))),
    ]
    for name, data in bad_inputs:
        client.send_raw(data)
        codes = status_codes(client.read_packets(until=is_status("BAD_PACKET")))
        ok = "BAD_PACKET" in codes and is_alive(client)
        log.info("S5 %-28s -> %s, connection open: %s", name, codes or "no answer", not client.closed)
        results.append((f"S5 {name}", ok))

    client.close()

    # A line one byte over MAX_LINE_BYTES on a fresh connection: the server must
    # drop this connection but keep running.
    client = login(args, args.user)
    over = padded_line(MAX_LINE_BYTES + 1) + b"\n"
    sent = client.send_raw(over)
    client.read_packets()
    dropped = client.closed or not is_alive(client)
    still_up = server_alive(args)
    log.info("S5 %d-byte line -> connection dropped: %s, server still up: %s",
             len(over) - 1, dropped, still_up)
    results.append((f"S5 line of {len(over) - 1} bytes", sent and dropped and still_up))
    client.close()

    # Flood: FLOOD_MESSAGES chat messages spread over FLOOD_SECONDS.
    client = login(args, args.user)
    start = time.time()
    for i in range(FLOOD_MESSAGES):
        client.send(chat(f"flood {i}"))
        time.sleep(FLOOD_SECONDS / FLOOD_MESSAGES)
    elapsed = time.time() - start
    answers = client.read_packets(timeout=READ_TIMEOUT_SEC)
    acks = sum(1 for p in answers if p.get("type") == "ACK")
    limited = status_codes(answers).count("RATE_LIMIT")
    alive = is_alive(client)
    log.info("S5 flood: %d messages in %.2fs -> %d ACK, %d RATE_LIMIT, server answers PING: %s",
             FLOOD_MESSAGES, elapsed, acks, limited, alive)
    results.append(("S5 flood", acks > 0 and limited > 0 and alive))
    client.close()
    return results


# ---------------------------------------------------------------- S6
def check_s6(args):
    """S6: a forged `sender` field is overwritten with the logged-in user's name."""
    attacker = login(args, args.user)
    observer = login(args, args.observer)
    forged = args.observer            # pretend to be the other user
    results = []
    if not args.db:
        log.warning("S6 without --db: only the receiver's view is checked, not chat.db")

    for receiver in ("", args.observer):
        pkt = chat(f"S6 forged sender test {new_msg_id()[:8]}", receiver=receiver, sender=forged)
        attacker.send(pkt)
        acked = any(p.get("type") == "ACK" and p.get("msg_id") == pkt["msg_id"]
                    for p in attacker.read_packets(
                        until=lambda p: p.get("type") == "ACK" and p.get("msg_id") == pkt["msg_id"]))
        got = [p for p in observer.read_packets(until=lambda p: p.get("msg_id") == pkt["msg_id"])
               if p.get("msg_id") == pkt["msg_id"]]
        seen_sender = got[0].get("sender") if got else None
        ok = acked and seen_sender == args.user
        if args.db:
            stored = stored_sender(args.db, pkt["msg_id"])
            log.info("S6 %s: database sender = %r", pkt["type"], stored)
            ok = ok and stored == args.user
        log.info("S6 %s: sent sender=%r, ACK: %s, receiver saw sender=%r",
                 pkt["type"], forged, acked, seen_sender)
        results.append((f"S6 {pkt['type']}", ok))

    attacker.close()
    observer.close()
    return results


def read_db(db_path, query, params=()):
    """Run a read-only query on the server's SQLite file and return all rows."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return conn.execute(query, params).fetchall()
    finally:
        conn.close()


def stored_sender(db_path, msg_id):
    """Return the stored sender of `msg_id`, or None."""
    rows = read_db(db_path, "SELECT sender FROM messages WHERE msg_id = ?", (msg_id,))
    return rows[0][0] if rows else None


def stored_payload(db_path, msg_id):
    """Return the stored text of `msg_id`, or None."""
    rows = read_db(db_path, "SELECT payload FROM messages WHERE msg_id = ?", (msg_id,))
    return rows[0][0] if rows else None


def existing_tables(db_path):
    """Return the names of the tables in chat.db."""
    return {row[0] for row in read_db(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}


# ---------------------------------------------------------------- S7
def wait_status(client, *codes):
    """Return the first STATUS code from `codes` that arrives, or None."""
    found = status_codes(client.read_packets(until=is_status(*codes)))
    return next((c for c in found if c in codes), None)


def check_s7(args):
    """S7: viewer can only read, user cannot use admin packets, admin can."""
    user = login(args, args.user)
    target = login(args, args.observer)
    admin = login(args, args.admin)
    results = []
    try:
        # A normal user may not kick or change roles (no privilege escalation).
        user.send(make_packet("KICK", receiver=args.observer, payload="test"))
        code = wait_status(user, FORBIDDEN)
        log.info("S7 user sends KICK -> %s", code)
        results.append(("S7 user cannot KICK", code == FORBIDDEN))

        user.send(make_packet("SET_ROLE", receiver=args.user, payload="admin"))
        code = wait_status(user, FORBIDDEN)
        log.info("S7 user tries to make itself admin -> %s", code)
        results.append(("S7 user cannot SET_ROLE", code == FORBIDDEN))

        # Admin makes the target a viewer: it can still read but not send.
        admin.send(make_packet("SET_ROLE", receiver=args.observer, payload="viewer"))
        changed = wait_status(target, ROLE_CHANGED)
        log.info("S7 admin sets %s to viewer -> target got %s", args.observer, changed)
        if changed is None:
            raise RuntimeError(f"admin could not change roles; start the server with --admin {args.admin}")

        pkt = chat("S7 viewer tries to write")
        target.send(pkt)
        answers = target.read_packets(until=is_status(FORBIDDEN))
        blocked = FORBIDDEN in status_codes(answers) and not any(
            p.get("type") == "ACK" and p.get("msg_id") == pkt["msg_id"] for p in answers)
        log.info("S7 viewer sends a message -> %s", status_codes(answers) or "no answer")
        results.append(("S7 viewer cannot send", blocked))

        pkt = chat("S7 message for the viewer")
        user.send(pkt)
        reads = any(p.get("msg_id") == pkt["msg_id"] for p in target.read_packets(
            until=lambda p: p.get("msg_id") == pkt["msg_id"]))
        log.info("S7 viewer receives a broadcast -> %s", reads)
        results.append(("S7 viewer can read", reads))

        # Back to user: sending works again.
        admin.send(make_packet("SET_ROLE", receiver=args.observer, payload="user"))
        wait_status(target, ROLE_CHANGED)
        pkt = chat("S7 user again")
        target.send(pkt)
        acked = any(p.get("type") == "ACK" for p in target.read_packets(
            until=lambda p: p.get("type") == "ACK" and p.get("msg_id") == pkt["msg_id"]))
        log.info("S7 role back to user, message ACK -> %s", acked)
        results.append(("S7 user can send again", acked))

        # Admin kicks the user: the user gets KICKED and the connection closes.
        admin.send(make_packet("KICK", receiver=args.user, payload="S7 test"))
        kicked = wait_status(user, "KICKED")
        user.read_packets()
        log.info("S7 admin kicks %s -> %s, connection closed: %s", args.user, kicked, user.closed)
        results.append(("S7 admin can KICK", kicked == "KICKED" and user.closed))
    finally:
        admin.send(make_packet("SET_ROLE", receiver=args.observer, payload="user"))
        for client in (user, target, admin):
            client.close()
    return results


CHECKS = {
    "s3": check_s3,
    "s4": check_s4,
    "s5": check_s5,
    "s6": check_s6,
    "s7": check_s7,
}


def build_arg_parser():
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(description="RelayHub security checks (S3-S7)")
    parser.add_argument("--host", default="127.0.0.1", help="server address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="server port")
    parser.add_argument("--check", default="all", choices=sorted(CHECKS) + ["all"],
                        help="which check to run")
    parser.add_argument("--user", default="sec_attacker", help="test account that sends the attacks")
    parser.add_argument("--observer", default="sec_observer", help="second test account (S4, S6, S7)")
    parser.add_argument("--admin", default="sec_admin", help="admin account, same name as server --admin (S7)")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="password of the test accounts")
    parser.add_argument("--db", default=None, help="server chat.db path, to confirm S6 in the database")
    parser.add_argument("--tls", action="store_true", help="connect with TLS 1.3")
    parser.add_argument("--cafile", default=None, help="server certificate for --tls")
    parser.add_argument("--log-level", default="INFO", help="logging level")
    parser.add_argument("--log-file", default=None, help="also write the output to this file")
    return parser


def main(argv=None):
    """Run the selected checks and exit with 1 if any of them failed."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.tls and not args.cafile:
        parser.error("--tls needs --cafile (the server's cert.pem)")
    if args.cafile and not os.path.isfile(args.cafile):
        parser.error(f"certificate not found: {args.cafile}")
    if args.db and not os.path.isfile(args.db):
        parser.error(f"database not found: {args.db}")

    handlers = [logging.StreamHandler(sys.stdout)]
    if args.log_file:
        os.makedirs(os.path.dirname(os.path.abspath(args.log_file)), exist_ok=True)
        handlers.append(logging.FileHandler(args.log_file, encoding="utf-8"))
    logging.basicConfig(level=args.log_level.upper(), handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s")
    args.ssl_context = None
    if args.tls:
        from security import create_client_ssl_context
        args.ssl_context = create_client_ssl_context(args.cafile)

    names = sorted(CHECKS) if args.check == "all" else [args.check]
    results = []
    for name in names:
        try:
            results.extend(CHECKS[name](args))
        except (OSError, RuntimeError) as exc:
            log.error("%s stopped: %s", name.upper(), exc)
            results.append((name.upper(), False))

    log.info("-" * 40)
    for name, ok in results:
        log.info("%-32s %s", name, "PASS" if ok else "FAIL")
    sys.exit(0 if all(ok for _, ok in results) else 1)


if __name__ == "__main__":
    main()

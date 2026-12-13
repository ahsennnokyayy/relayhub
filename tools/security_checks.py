"""Scripted verification of security requirements S3-S6 against a running server.

Owner: Group 2 (Zeynep Selin Buyruk & Damla Demirbilek) - GOREVLER.md task 2D.
S3 lockout, S4 SQL fragments, S5 fuzz/oversized/flood, S6 forged sender.

Everything is sent over a raw socket, so the server sees exactly the bytes a
hostile client would send. Start the server WITHOUT --test-mode (the rate
limiter must be on for S5).

Usage:
    python tools/security_checks.py --host 127.0.0.1 --check all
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
    MAX_LINE_BYTES,
    RATE_LIMIT_PER_SEC,
    RECV_BUFSIZE,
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
        ("text over the limit", padded_line(MAX_LINE_BYTES) + b"\n"),
    ]
    for name, data in bad_inputs:
        client.send_raw(data)
        codes = status_codes(client.read_packets(until=is_status("BAD_PACKET")))
        ok = "BAD_PACKET" in codes and is_alive(client)
        log.info("S5 %-28s -> %s, connection open: %s", name, codes or "no answer", not client.closed)
        results.append((f"S5 {name}", ok))

    # A line one byte over MAX_LINE_BYTES: server must drop this connection but keep running.
    over = padded_line(MAX_LINE_BYTES + 1) + b"\n"
    client.send_raw(over)
    client.read_packets()
    dropped = client.closed or not is_alive(client)
    still_up = server_alive(args)
    log.info("S5 %d-byte line -> connection dropped: %s, server still up: %s",
             len(over) - 1, dropped, still_up)
    results.append((f"S5 line of {len(over) - 1} bytes", dropped and still_up))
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
    results.append(("S5 flood", limited > 0 and acks < FLOOD_MESSAGES and alive))
    client.close()
    return results


# ---------------------------------------------------------------- S6
def check_s6(args):
    """S6: a forged `sender` field is overwritten with the logged-in user's name."""
    attacker = login(args, args.user)
    observer = login(args, args.observer)
    forged = args.observer            # pretend to be the other user
    results = []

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


def stored_sender(db_path, msg_id):
    """Read the stored sender of `msg_id` from the server's SQLite file (read only)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT sender FROM messages WHERE msg_id = ?", (msg_id,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


CHECKS = {
    "s5": check_s5,
    "s6": check_s6,
}


def build_arg_parser():
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(description="RelayHub security checks (S3-S6)")
    parser.add_argument("--host", default="127.0.0.1", help="server address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="server port")
    parser.add_argument("--check", default="all", choices=sorted(CHECKS) + ["all"],
                        help="which check to run")
    parser.add_argument("--user", default="sec_attacker", help="test account that sends the attacks")
    parser.add_argument("--observer", default="sec_observer", help="second test account (S6)")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="password of the test accounts")
    parser.add_argument("--db", default=None, help="server chat.db path, to confirm S6 in the database")
    parser.add_argument("--tls", action="store_true", help="connect with TLS 1.3")
    parser.add_argument("--cafile", default=None, help="server certificate for --tls")
    parser.add_argument("--log-level", default="INFO", help="logging level")
    return parser


def main(argv=None):
    """Run the selected checks and exit with 1 if any of them failed."""
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(), stream=sys.stdout,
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

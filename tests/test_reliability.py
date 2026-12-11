"""Unit tests for reliability.py (Group 3)."""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from protocol import MAX_LINE_BYTES, ProtocolError, encode_packet, make_packet
from reliability import (
    DuplicateFilter, Heartbeat, PacketBuffer, PendingTracker, backoff_delay,
)

MSG_ID = "a" * 32


def pkt(text="hi", msg_id=MSG_ID):
    """Return a broadcast packet for tests."""
    return make_packet("MSG_BROADCAST", sender="ali", payload=text, msg_id=msg_id)


class TestPacketBuffer(unittest.TestCase):
    def test_two_packets_in_one_feed(self):
        buf = PacketBuffer()
        data = encode_packet(pkt("bir")) + encode_packet(pkt("iki"))
        result = buf.feed(data)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["payload"], "bir")
        self.assertEqual(result[1]["payload"], "iki")

    def test_split_inside_multibyte_character(self):
        buf = PacketBuffer()
        data = encode_packet(pkt("Merhaba şişe"))
        cut = data.index("ş".encode("utf-8")) + 1  # middle of the 2-byte character
        out = buf.feed(data[:cut]) + buf.feed(data[cut:cut + 5]) + buf.feed(data[cut + 5:])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["payload"], "Merhaba şişe")

    def test_line_too_long(self):
        buf = PacketBuffer()
        with self.assertRaises(ProtocolError) as ctx:
            buf.feed(b"x" * (MAX_LINE_BYTES + 1) + b"\n")
        self.assertEqual(ctx.exception.code, "LINE_TOO_LONG")
        with self.assertRaises(ProtocolError):
            PacketBuffer().feed(b"y" * (MAX_LINE_BYTES + 1))  # no newline at all

    def test_bad_json_and_empty_lines(self):
        out = PacketBuffer().feed(b"\n{bozuk\n" + encode_packet(pkt()))
        self.assertEqual(len(out), 2)
        self.assertIsInstance(out[0], ProtocolError)
        self.assertIsInstance(out[1], dict)


class TestPendingTracker(unittest.TestCase):
    def test_retry_then_expire(self):
        t = PendingTracker()
        t.add(pkt(), 100.0)
        self.assertEqual(t.due_for_retry(104.0), [])
        for i in range(3):
            self.assertEqual(len(t.due_for_retry(105.0 + 5 * i)), 1)
        self.assertEqual(t.due_for_retry(120.0), [])
        self.assertEqual(t.expired(119.0), [])
        self.assertEqual(t.expired(120.0), [MSG_ID])
        self.assertEqual(t.all_pending(), [])

    def test_ack_removes(self):
        t = PendingTracker()
        t.add(pkt(), 0.0)
        self.assertTrue(t.ack(MSG_ID))
        self.assertFalse(t.ack(MSG_ID))
        self.assertEqual(t.due_for_retry(100.0), [])
        self.assertEqual(t.expired(100.0), [])


class TestDuplicateFilter(unittest.TestCase):
    def test_seen_and_eviction(self):
        f = DuplicateFilter(maxlen=1000)
        self.assertFalse(f.seen("id0"))
        self.assertTrue(f.seen("id0"))
        for i in range(1, 1001):
            f.seen(f"id{i}")
        self.assertFalse(f.seen("id0"))  # oldest was forgotten


class TestBackoffAndHeartbeat(unittest.TestCase):
    def test_backoff_ranges(self):
        bases = [1, 2, 4, 8, 16, 30, 30, 30]
        for attempt, base in enumerate(bases):
            for _ in range(50):
                d = backoff_delay(attempt, random)
                self.assertGreaterEqual(d, base * 0.8)
                self.assertLessEqual(d, base * 1.2)

    def test_heartbeat(self):
        h = Heartbeat()
        h.on_send(0.0)
        h.on_receive(0.0)
        self.assertFalse(h.needs_ping(14.9))
        self.assertTrue(h.needs_ping(15.0))
        self.assertFalse(h.is_dead(44.9))
        self.assertTrue(h.is_dead(45.0))
        h.on_receive(40.0)
        self.assertFalse(h.is_dead(60.0))


if __name__ == "__main__":
    unittest.main()

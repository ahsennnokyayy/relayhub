"""Unit tests for protocol.py.

Owner: Group 2
Planned tests (GOREVLER.md section 3 and 5): Encode/decode round trip; LINE_TOO_LONG.
Run all tests from the repository root:  python -m unittest discover tests -v
"""

import re
import unittest

from protocol import (
    CLIENT_TYPES, DEFAULT_ROLE, FORBIDDEN, HISTORY_LIMIT, MAX_LINE_BYTES, MAX_TEXT_CHARS,
    MSG_ID_LEN, PACKET_FIELDS, ROLE_CHANGED, ROLES, SERVER_NAME, ProtocolError, decode_line, encode_packet, history_packets, make_packet, new_msg_id,
    now_hhmmss, status_packet,
)


def _packet_of_size(size):
    """Return a MSG_BROADCAST packet whose encoded line (without newline) is `size` bytes."""
    pkt = make_packet("MSG_BROADCAST", sender="ayse", payload="", msg_id=new_msg_id(),
                      timestamp="14:32:05")
    base = len(encode_packet(pkt)) - 1
    pkt["payload"] = "a" * (size - base)
    return pkt


class TestProtocol(unittest.TestCase):

    def test_round_trip_turkish_and_emoji(self):
        """Test 1: Turkish characters and emoji survive encode -> decode unchanged."""
        text = "Merhaba çğıöşü ÇĞİÖŞÜ 😀🎉👍🏽"
        pkt = make_packet("MSG_BROADCAST", sender="zeynep", payload=text, msg_id=new_msg_id())
        line = encode_packet(pkt)
        self.assertTrue(line.endswith(b"\n"))
        self.assertEqual(line.count(b"\n"), 1)
        self.assertIn(text.encode("utf-8"), line)  # ensure_ascii=False: no \\u escapes
        self.assertEqual(decode_line(line[:-1]), pkt)

    def test_round_trip_status_packet(self):
        """A STATUS packet with a dict payload and a user list survives a round trip."""
        pkt = status_packet("LOGIN_OK", "Hoş geldin", ["ali", "ayşe"])
        self.assertEqual(decode_line(encode_packet(pkt)[:-1]), pkt)

    def test_line_too_long(self):
        """Test 2: a packet over 8192 bytes raises ProtocolError("LINE_TOO_LONG")."""
        with self.assertRaises(ProtocolError) as ctx:
            encode_packet(_packet_of_size(MAX_LINE_BYTES + 1))
        self.assertEqual(ctx.exception.code, "LINE_TOO_LONG")

    def test_line_exactly_at_limit_is_allowed(self):
        """A line of exactly 8192 bytes (newline excluded) is accepted."""
        line = encode_packet(_packet_of_size(MAX_LINE_BYTES))
        self.assertEqual(len(line), MAX_LINE_BYTES + 1)
        self.assertTrue(decode_line(line[:-1])["payload"])

    def test_multibyte_characters_count_as_bytes(self):
        """The limit counts UTF-8 bytes, not characters (emoji = 4 bytes)."""
        pkt = make_packet("MSG_BROADCAST", sender="ayse", payload="😀" * 2100,
                          msg_id=new_msg_id())
        with self.assertRaises(ProtocolError) as ctx:
            encode_packet(pkt)
        self.assertEqual(ctx.exception.code, "LINE_TOO_LONG")

    def test_decode_oversized_line(self):
        """decode_line rejects a received line longer than 8192 bytes."""
        with self.assertRaises(ProtocolError) as ctx:
            decode_line(b"{" + b" " * MAX_LINE_BYTES + b"}")
        self.assertEqual(ctx.exception.code, "LINE_TOO_LONG")

    def test_decode_bad_input(self):
        """Broken JSON, invalid UTF-8 and non-object JSON raise BAD_JSON."""
        for line in (b'{"type":', b"\xff\xfe\x00", b"[1, 2, 3]", b'"text"', b""):
            with self.subTest(line=line):
                with self.assertRaises(ProtocolError) as ctx:
                    decode_line(line)
                self.assertEqual(ctx.exception.code, "BAD_JSON")

    def test_make_packet_has_all_fields(self):
        """make_packet fills all six fields and a HH:MM:SS timestamp."""
        pkt = make_packet("PING")
        self.assertEqual(set(pkt), set(PACKET_FIELDS))
        self.assertEqual(pkt["receiver"], "")
        self.assertRegex(pkt["timestamp"], r"^\d{2}:\d{2}:\d{2}$")
        self.assertEqual(make_packet("PING", timestamp="01:02:03")["timestamp"], "01:02:03")

    def test_status_packet(self):
        """status_packet is sent by SERVER and always carries code, text and users."""
        pkt = status_packet("BAD_PACKET")
        self.assertEqual(pkt["type"], "STATUS")
        self.assertEqual(pkt["sender"], SERVER_NAME)
        self.assertEqual(pkt["payload"], {"code": "BAD_PACKET", "text": "", "users": []})

    def test_new_msg_id_and_time(self):
        """new_msg_id is 32 lowercase hex characters and unique; now_hhmmss is HH:MM:SS."""
        a, b = new_msg_id(), new_msg_id()
        self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", a))
        self.assertNotEqual(a, b)
        self.assertRegex(now_hhmmss(), r"^\d{2}:\d{2}:\d{2}$")


def _history_item(text, sender="kullanici_adi_20ch"):
    """Return one HISTORY entry in the format of PROTOKOL.md 3.2."""
    return {"msg_id": new_msg_id(), "sender": sender, "receiver": "",
            "timestamp": "14:32:05", "payload": text}


class TestHistoryPackets(unittest.TestCase):

    def check(self, messages):
        """Every packet fits the limit and the messages come back in the same order."""
        packets = history_packets(messages)
        for pkt in packets:
            self.assertEqual(pkt["type"], "HISTORY")
            self.assertEqual(pkt["sender"], SERVER_NAME)
            self.assertLessEqual(len(encode_packet(pkt)) - 1, MAX_LINE_BYTES)
        joined = [m for pkt in packets for m in decode_line(encode_packet(pkt)[:-1])["payload"]]
        self.assertEqual(joined, messages)
        return packets

    def test_small_history_is_one_packet(self):
        """A short history still goes in a single packet."""
        self.assertEqual(len(self.check([_history_item("selam")] * 3)), 1)

    def test_empty_history(self):
        """No messages gives one HISTORY packet with an empty list."""
        packets = self.check([])
        self.assertEqual(len(packets), 1)
        self.assertEqual(packets[0]["payload"], [])

    def test_large_history_is_split(self):
        """50 Turkish messages of 200 characters are split and nothing is lost."""
        messages = [_history_item("ş" * 200) for _ in range(HISTORY_LIMIT)]
        self.assertGreater(len(self.check(messages)), 1)

    def test_longest_message_fits(self):
        """Even 50 maximum-length emoji messages fit one per packet."""
        messages = [_history_item("😀" * MAX_TEXT_CHARS) for _ in range(HISTORY_LIMIT)]
        self.assertEqual(len(self.check(messages)), HISTORY_LIMIT)

    def test_msg_id_len(self):
        """MSG_ID_LEN matches new_msg_id()."""
        self.assertEqual(len(new_msg_id()), MSG_ID_LEN)



class TestRoleConstants(unittest.TestCase):

    def test_role_packets_and_codes(self):
        """KICK and SET_ROLE are client types; FORBIDDEN/ROLE_CHANGED work as STATUS codes."""
        self.assertIn("KICK", CLIENT_TYPES)
        self.assertIn("SET_ROLE", CLIENT_TYPES)
        self.assertIn(DEFAULT_ROLE, ROLES)
        for code in (FORBIDDEN, ROLE_CHANGED):
            with self.subTest(code=code):
                pkt = decode_line(encode_packet(status_packet(code, "veli")).rstrip(b"\n"))
                self.assertEqual(pkt["payload"]["code"], code)
                self.assertEqual(pkt["sender"], SERVER_NAME)


if __name__ == "__main__":
    unittest.main()

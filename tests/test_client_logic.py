"""Unit tests for client.py.

Owner: Group 5
These tests exercise only the pure-Python logic in client.py (ChatState,
role handling, slash-command parsing, format_kicked_message,
format_message_line, format_login_error, parse_args). No Tkinter window is
ever created, so the suite runs headlessly on any machine.

Run all tests from the repository root:  python -m unittest discover tests -v
"""

import unittest

from client import (
    ChatState,
    format_kicked_message,
    format_login_error,
    format_message_line,
    parse_args,
    parse_command,
)
from protocol import new_msg_id


def make_pkt(sender, payload, receiver="", msg_id="", ptype="MSG_BROADCAST", timestamp="14:32:05"):
    """Build a minimal message packet dict for the tests below."""
    return {
        "type": ptype,
        "sender": sender,
        "receiver": receiver,
        "timestamp": timestamp,
        "payload": payload,
        "msg_id": msg_id or new_msg_id(),
    }


class TestFormatMessageLine(unittest.TestCase):
    """format_message_line(pkt, me) output, including Turkish characters and emoji."""

    def test_basic_format(self):
        pkt = make_pkt("ayse", "Hello", timestamp="14:32:05")
        self.assertEqual(format_message_line(pkt, "mehmet"), "[14:32:05] ayse: Hello")

    def test_turkish_characters_preserved(self):
        pkt = make_pkt("beyza", "Günaydın, nasılsın? Çok iyiyim, teşekkür ederim.", timestamp="09:00:00")
        line = format_message_line(pkt, "ali")
        self.assertIn("Günaydın, nasılsın? Çok iyiyim, teşekkür ederim.", line)
        self.assertTrue(line.startswith("[09:00:00] beyza: "))

    def test_emoji_preserved(self):
        pkt = make_pkt("ali", "Harika bir demo oldu 😀🎉", timestamp="20:15:00")
        line = format_message_line(pkt, "ayse")
        self.assertEqual(line, "[20:15:00] ali: Harika bir demo oldu 😀🎉")


class TestHandleEventMessages(unittest.TestCase):
    """handle_event routes broadcast/private messages correctly and ignores duplicates."""

    def setUp(self):
        self.state = ChatState("ayse")

    def test_broadcast_goes_to_general(self):
        pkt = make_pkt("mehmet", "Hello everyone", ptype="MSG_BROADCAST")
        result = self.state.handle_event(("message", pkt))
        self.assertEqual(result["key"], "")
        self.assertEqual(len(self.state.conversations[""]), 1)

    def test_private_message_goes_to_peer_conversation(self):
        pkt = make_pkt("mehmet", "Hi there", receiver="ayse", ptype="MSG_PRIVATE")
        result = self.state.handle_event(("message", pkt))
        self.assertEqual(result["key"], "mehmet")
        self.assertEqual(len(self.state.conversations["mehmet"]), 1)

    def test_own_private_message_uses_receiver_as_key(self):
        pkt = make_pkt("ayse", "Hi back", receiver="mehmet", ptype="MSG_PRIVATE")
        result = self.state.handle_event(("message", pkt))
        self.assertEqual(result["key"], "mehmet")

    def test_duplicate_msg_id_is_ignored(self):
        msg_id = new_msg_id()
        pkt = make_pkt("mehmet", "Hello", msg_id=msg_id)
        self.state.handle_event(("message", pkt))
        result = self.state.handle_event(("message", pkt))  # same msg_id again
        self.assertTrue(result.get("duplicate"))
        self.assertEqual(len(self.state.conversations[""]), 1)


class TestUnreadBadges(unittest.TestCase):
    """Private message unread badge increments and clears on chat selection."""

    def setUp(self):
        self.state = ChatState("ayse")

    def test_unread_increments_for_inactive_conversation(self):
        pkt1 = make_pkt("mehmet", "One", receiver="ayse", ptype="MSG_PRIVATE")
        pkt2 = make_pkt("mehmet", "Two", receiver="ayse", ptype="MSG_PRIVATE")
        self.state.handle_event(("message", pkt1))
        self.state.handle_event(("message", pkt2))
        rows = dict((key, unread) for key, _label, unread in self.state.visible_rows())
        self.assertEqual(rows["mehmet"], 2)

    def test_no_unread_while_conversation_is_active(self):
        self.state.select("mehmet")
        pkt = make_pkt("mehmet", "Hi", receiver="ayse", ptype="MSG_PRIVATE")
        self.state.handle_event(("message", pkt))
        rows = dict((key, unread) for key, _label, unread in self.state.visible_rows())
        self.assertEqual(rows["mehmet"], 0)

    def test_selecting_conversation_clears_unread(self):
        pkt = make_pkt("mehmet", "Hi", receiver="ayse", ptype="MSG_PRIVATE")
        self.state.handle_event(("message", pkt))
        self.state.select("mehmet")
        rows = dict((key, unread) for key, _label, unread in self.state.visible_rows())
        self.assertEqual(rows["mehmet"], 0)


class TestChunkedHistory(unittest.TestCase):
    """Chunked HISTORY packets append in order without duplicating existing msg_ids."""

    def setUp(self):
        self.state = ChatState("ayse")

    def test_history_chunks_append_in_order(self):
        chunk1 = [make_pkt("ali", "msg1"), make_pkt("ali", "msg2")]
        chunk2 = [make_pkt("ali", "msg3")]
        self.state.handle_event(("history", chunk1))
        self.state.handle_event(("history", chunk2))
        lines = [entry["line"].split(": ", 1)[1] for entry in self.state.conversations[""]]
        self.assertEqual(lines, ["msg1", "msg2", "msg3"])

    def test_history_does_not_duplicate_existing_msg_id(self):
        msg_id = new_msg_id()
        pkt = make_pkt("ali", "Hello again", msg_id=msg_id)
        # Received live first (e.g. right before a reconnect triggers history resend).
        self.state.handle_event(("message", pkt))
        # The same message also arrives inside a HISTORY chunk after reconnect.
        self.state.handle_event(("history", [pkt]))
        self.assertEqual(len(self.state.conversations[""]), 1)

    def test_history_does_not_increase_unread_count(self):
        pkt = make_pkt("mehmet", "Old private message", receiver="ayse", ptype="MSG_PRIVATE")
        self.state.handle_event(("history", [pkt]))
        rows = dict((key, unread) for key, _label, unread in self.state.visible_rows())
        self.assertEqual(rows.get("mehmet", 0), 0)

    def test_history_group_message_without_type_goes_to_general(self):
        # Real server HISTORY items only contain msg_id, sender, receiver, timestamp, payload.
        hist_item = {
            "msg_id": new_msg_id(), "sender": "mehmet", "receiver": "",
            "timestamp": "12:00:00", "payload": "Group history",
        }
        self.state.handle_event(("history", [hist_item]))
        self.assertEqual(len(self.state.conversations[""]), 1)
        self.assertNotIn("mehmet", self.state.conversations)

    def test_history_own_message_is_marked_ack(self):
        hist_item = {
            "msg_id": new_msg_id(), "sender": "ayse", "receiver": "",
            "timestamp": "12:01:00", "payload": "My past message",
        }
        self.state.handle_event(("history", [hist_item]))
        self.assertEqual(self.state.conversations[""][0]["status"], "ack")


class TestDeliveryStatus(unittest.TestCase):
    """ack and not_delivered events update message delivery status (pending -> ack / failed)."""

    def setUp(self):
        self.state = ChatState("ayse")

    def test_own_message_starts_pending(self):
        _key, entry = self.state.add_own_message(new_msg_id(), "Hello", "", "10:00:00")
        self.assertEqual(entry["status"], "pending")

    def test_ack_updates_status(self):
        msg_id = new_msg_id()
        self.state.add_own_message(msg_id, "Hello", "", "10:00:00")
        self.state.handle_event(("ack", msg_id))
        self.assertEqual(self.state.conversations[""][0]["status"], "ack")

    def test_not_delivered_updates_status(self):
        msg_id = new_msg_id()
        self.state.add_own_message(msg_id, "Hello", "", "10:00:00")
        self.state.handle_event(("not_delivered", msg_id))
        self.assertEqual(self.state.conversations[""][0]["status"], "failed")

    def test_ack_for_unknown_msg_id_is_ignored_safely(self):
        result = self.state.handle_event(("ack", "no-such-id"))
        self.assertIsNone(result["result"])


class TestUsersJoinLeaveKickedAndArgs(unittest.TestCase):
    """users, join, leave, offline private chats, KICKED message, parse_args, and login errors."""

    def setUp(self):
        self.state = ChatState("ayse")

    def test_users_event_excludes_self(self):
        self.state.handle_event(("users", ["ayse", "mehmet", "ali"]))
        self.assertEqual(sorted(self.state.online_users), ["ali", "mehmet"])

    def test_join_adds_user_and_system_line(self):
        self.state.handle_event(("join", "mehmet"))
        self.assertIn("mehmet", self.state.online_users)
        self.assertEqual(self.state.conversations[""][-1]["kind"], "system")

    def test_leave_removes_user_and_system_line(self):
        self.state.handle_event(("join", "mehmet"))
        self.state.handle_event(("leave", "mehmet"))
        self.assertNotIn("mehmet", self.state.online_users)
        self.assertIn("left the chat", self.state.conversations[""][-1]["line"])

    def test_private_chat_stays_in_visible_rows_after_peer_leaves(self):
        self.state.handle_event(("join", "mehmet"))
        self.state.add_own_message(new_msg_id(), "Selam", "mehmet", "14:00:00")
        self.state.handle_event(("leave", "mehmet"))
        self.assertNotIn("mehmet", self.state.online_users)
        rows = {key: label for key, label, _unread in self.state.visible_rows()}
        self.assertIn("mehmet", rows)
        self.assertIn("offline", rows["mehmet"])

    def test_incoming_private_chat_stays_in_visible_rows_after_peer_leaves_and_rejoins(self):
        self.state.handle_event(("join", "mehmet"))
        pkt = make_pkt("mehmet", "Merhaba", receiver="ayse", ptype="MSG_PRIVATE")
        self.state.handle_event(("message", pkt))
        self.state.handle_event(("leave", "mehmet"))
        visible_keys = [key for key, _label, _unread in self.state.visible_rows()]
        self.assertEqual(visible_keys.count("mehmet"), 1)
        # Rejoining moves peer back to online list without duplication.
        self.state.handle_event(("join", "mehmet"))
        rows = [(key, label) for key, label, _unread in self.state.visible_rows() if key == "mehmet"]
        self.assertEqual(rows, [("mehmet", "mehmet")])

    def test_status_event_adds_system_line(self):
        result = self.state.handle_event(("status", "RATE_LIMIT", "Rate limit exceeded"))
        self.assertEqual(result["code"], "RATE_LIMIT")
        self.assertIn("Rate limit exceeded", self.state.conversations[""][-1]["line"])

    def test_format_kicked_message_includes_reason(self):
        msg = format_kicked_message("Kicked by admin ali")
        self.assertIn("Kicked by admin ali", msg)

    def test_format_kicked_message_handles_empty_reason(self):
        msg = format_kicked_message("")
        self.assertTrue(len(msg) > 0)

    def test_parse_args_defaults(self):
        args = parse_args([])
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.user, "")

    def test_parse_args_overrides(self):
        args = parse_args(["--host", "192.168.1.20", "--port", "6000", "--user", "ayse"])
        self.assertEqual(args.host, "192.168.1.20")
        self.assertEqual(args.port, 6000)
        self.assertEqual(args.user, "ayse")

    def test_format_login_error_known_code_mentions_wait(self):
        message = format_login_error("LOCKED", "")
        self.assertIn("60", message)

    def test_format_login_error_unknown_code_falls_back_to_text(self):
        message = format_login_error("SOME_NEW_CODE", "Server said something new")
        self.assertEqual(message, "Server said something new")


class TestRolesAndCommands(unittest.TestCase):
    """Role transitions (admin/user/viewer) and /kick, /role slash command parsing."""

    def setUp(self):
        self.state = ChatState("ayse")

    def test_default_role_is_user_and_can_send(self):
        self.assertEqual(self.state.role, "user")
        self.assertTrue(self.state.can_send())
        self.assertFalse(self.state.is_admin())

    def test_viewer_role_disables_sending_and_user_reenables_it(self):
        first = self.state.handle_event(("role", "viewer"))
        self.assertEqual(self.state.role, "viewer")
        self.assertFalse(self.state.can_send())
        self.assertFalse(first["changed"])

        second = self.state.handle_event(("role", "user"))
        self.assertEqual(self.state.role, "user")
        self.assertTrue(self.state.can_send())
        self.assertTrue(second["changed"])
        self.assertIn("user", second["entry"]["line"])

    def test_admin_role_enables_admin_flag(self):
        self.state.handle_event(("role", "admin"))
        self.assertTrue(self.state.is_admin())
        self.assertTrue(self.state.can_send())

    def test_unknown_role_event_is_ignored(self):
        self.state.handle_event(("role", "user"))
        result = self.state.handle_event(("role", "superadmin"))
        self.assertEqual(self.state.role, "user")
        self.assertFalse(result["changed"])

    def test_parse_command_ignores_normal_messages(self):
        self.assertIsNone(parse_command("Hello everyone"))
        self.assertIsNone(parse_command("   normal text"))

    def test_parse_command_kick_valid_and_invalid(self):
        self.assertEqual(parse_command("/kick mehmet"), {"cmd": "kick", "username": "mehmet"})
        self.assertEqual(parse_command("/kick")["cmd"], "error")
        self.assertEqual(parse_command("/kick SERVER")["cmd"], "error")

    def test_parse_command_role_valid_and_invalid(self):
        self.assertEqual(
            parse_command("/role mehmet viewer"),
            {"cmd": "role", "username": "mehmet", "role": "viewer"},
        )
        self.assertEqual(
            parse_command("/role ali ADMIN"),
            {"cmd": "role", "username": "ali", "role": "admin"},
        )
        self.assertEqual(parse_command("/role mehmet")["cmd"], "error")
        self.assertEqual(parse_command("/role mehmet owner")["cmd"], "error")

    def test_parse_command_unknown_command(self):
        result = parse_command("/ban mehmet")
        self.assertEqual(result["cmd"], "error")


if __name__ == "__main__":
    unittest.main()

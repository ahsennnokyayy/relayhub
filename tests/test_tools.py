"""Unit tests for tools/stress_test.py and tools/plot_results.py.

Owner: Group 1
Covers the calculations behind the report: RTT statistics, throughput, RDT 3.0 D_trans and
U_sender (GOREVLER.md 1D), event counting, CSV writing and reading, and the figure/table output
of plot_results.main(). No server is started.
The plot_results tests are skipped when matplotlib is not installed.
Run all tests from the repository root:  python -m unittest discover tests -v
"""

import csv
import math
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools"))

import stress_test as st  # noqa: E402
from protocol import encode_packet, make_packet, new_msg_id  # noqa: E402

try:
    import plot_results as pr  # noqa: E402
except ModuleNotFoundError as exc:
    # Only a missing matplotlib skips the plot tests; any other import error must fail.
    if exc.name is None or exc.name.split(".")[0] != "matplotlib":
        raise
    pr = None


def make_run(username, sent, acked, rtt_log, sizes=None):
    """Return a ClientRun filled with send times, sizes, ACK times and rtt_log entries."""
    run = st.ClientRun(username)
    run.sent = dict(sent)
    run.sizes = dict(sizes or {})
    run.acked = dict(acked)
    run.rtt_log = list(rtt_log)
    return run


class TestHelpers(unittest.TestCase):

    def test_username(self):
        """Stress users are stress_01, stress_02, ... (GOREVLER.md 1C)."""
        self.assertEqual(st.make_username(1), "stress_01")
        self.assertEqual(st.make_username(50), "stress_50")

    def test_parse_interval(self):
        """--interval defaults to 0 (no pause); negative or non-finite values are rejected."""
        self.assertEqual(st.parse_args(["--out", "x.csv"]).interval, 0.0)
        self.assertEqual(st.parse_args(["--out", "x.csv", "--interval", "10"]).interval, 10.0)
        for bad in ("-1", "nan", "inf"):
            with self.subTest(value=bad), mock.patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    st.parse_args(["--out", "x.csv", "--interval", bad])

    def test_wait_until_handles_events(self):
        """wait_until returns at the target time and records the events that arrived meanwhile."""
        run = st.ClientRun("stress_01")
        run.events = queue.Queue()
        run.events.put(("ack", "m1"))
        pending = {"m1"}
        target = time.perf_counter() + 0.05
        st.wait_until(run, target, pending, threading.Event())
        self.assertGreaterEqual(time.perf_counter(), target)
        self.assertIn("m1", run.acked)
        self.assertEqual(pending, set())

    def test_wait_until_records_broadcasts(self):
        """Broadcasts that arrive while waiting get their receive time."""
        run = st.ClientRun("stress_01")
        run.events = queue.Queue()
        run.events.put(("message", {"msg_id": "m9"}))
        st.wait_until(run, time.perf_counter() + 0.05, set(), threading.Event())
        self.assertEqual([msg_id for msg_id, _ in run.received], ["m9"])

    def test_wait_until_stops_early(self):
        """wait_until returns promptly on stop or KICKED instead of waiting for the target."""
        for kicked in (False, True):
            with self.subTest(kicked=kicked):
                run = st.ClientRun("stress_01")
                run.events = queue.Queue()
                stop = threading.Event()
                if kicked:
                    run.events.put(("status", "KICKED"))
                else:
                    stop.set()
                started = time.perf_counter()
                st.wait_until(run, started + 10.0, set(), stop)
                self.assertLess(time.perf_counter() - started, 2 * st.EVENT_POLL_SEC)
                self.assertEqual(run.kicked, kicked)

    def test_send_messages_interval_stops_without_sending(self):
        """With --interval a stop during the wait sends nothing."""
        run = st.ClientRun("stress_01")
        run.events = queue.Queue()
        run.conn = mock.Mock()
        stop = threading.Event()
        stop.set()
        cfg = SimpleNamespace(mode=st.MODE_STOPWAIT, messages=3, size=10, interval=10.0)
        with mock.patch.object(st, "random") as rnd:
            rnd.uniform.return_value = 0.0
            st.send_messages(run, cfg, stop)
        run.conn.send_chat.assert_not_called()

    def test_send_messages_interval_spacing(self):
        """A late send moves the next one: sends stay at least one interval apart."""
        run = st.ClientRun("stress_01")
        run.events = queue.Queue()
        sends = iter(range(3))
        run.conn = mock.Mock()
        run.conn.send_chat.side_effect = lambda text: f"m{next(sends)}"
        targets = []
        cfg = SimpleNamespace(mode=st.MODE_PIPELINE, messages=3, size=10, interval=5.0)
        clock = iter([100.0, 100.0, 107.0, 112.0, 112.0])  # start, send 0, late send 1, ...

        def fake_wait(run_, target, pending, stop):
            targets.append(target)

        with mock.patch.object(st, "random") as rnd, \
                mock.patch.object(st, "wait_until", side_effect=fake_wait), \
                mock.patch.object(st.time, "perf_counter", side_effect=lambda: next(clock)), \
                mock.patch.object(st, "collect_acks"):
            rnd.uniform.return_value = 0.0
            st.send_messages(run, cfg, threading.Event())
        self.assertEqual(targets, [100.0, 105.0, 112.0])

    def test_build_text_length(self):
        """Message text has exactly the requested length and starts with the user tag."""
        for size in (50, 200, 500, 1000):
            with self.subTest(size=size):
                text = st.build_text("stress_07", 3, size)
                self.assertEqual(len(text), size)
                self.assertTrue(text.startswith("stress_07:000003:"))
        self.assertEqual(len(st.build_text("stress_07", 3, 5)), 5)

    def test_packet_size(self):
        """Packet size counts UTF-8 bytes: an ASCII letter adds one byte, a Turkish letter two."""
        msg_id = new_msg_id()
        base = st.packet_size("stress_01", "a" * 200, msg_id)
        self.assertEqual(base, len(encode_packet(make_packet(
            "MSG_BROADCAST", sender="stress_01", payload="a" * 200, msg_id=msg_id,
            timestamp="00:00:00"))))
        self.assertEqual(st.packet_size("stress_01", "a" * 201, msg_id), base + 1)
        self.assertEqual(st.packet_size("stress_01", "a" * 200 + "ş", msg_id), base + 2)

    def test_e2e_path(self):
        """The end-to-end CSV sits next to the RTT CSV with the _e2e suffix."""
        self.assertEqual(st.e2e_path(os.path.join("results", "e3_stopwait.csv")),
                         os.path.join("results", "e3_stopwait_e2e.csv"))
        self.assertEqual(st.e2e_path("out"), "out_e2e.csv")

    def test_countdown(self):
        """Countdown is done after every client has counted down, or at once for zero."""
        self.assertTrue(st.Countdown(0).done.is_set())
        countdown = st.Countdown(2)
        countdown.count_down()
        self.assertFalse(countdown.done.is_set())
        countdown.count_down()
        self.assertTrue(countdown.done.is_set())


class TestStatistics(unittest.TestCase):

    def test_percentile_nearest_rank(self):
        """p95 uses the nearest-rank method."""
        values = list(range(1, 101))
        self.assertEqual(st.percentile(values, st.P95_FRACTION), 95)
        self.assertEqual(st.percentile([20, 10], st.P95_FRACTION), 20)
        self.assertEqual(st.percentile([7], st.P95_FRACTION), 7)

    def test_describe(self):
        """describe gives (mean, p95, max), or three Nones for an empty list."""
        self.assertEqual(st.describe([]), (None, None, None))
        self.assertEqual(st.describe(list(range(1, 21))), (10.5, 19, 20))

    def test_rdt_metrics(self):
        """D_trans = L / R and U_sender = D_trans / (RTT + D_trans)."""
        # 1250 bytes = 10,000 bits; at 10 Mbit/s that takes 1 ms.
        d_trans_ms, u_sender = st.rdt_metrics(1250, 9.0, 10_000_000)
        self.assertAlmostEqual(d_trans_ms, 1.0)
        self.assertAlmostEqual(u_sender, 0.1)

    def test_valid_rtt(self):
        """Only finite, non-negative numbers are accepted as RTT values."""
        self.assertTrue(st.valid_rtt(0))
        self.assertTrue(st.valid_rtt(12.5))
        for bad in (-1.0, math.nan, math.inf, "5", None, True):
            with self.subTest(value=bad):
                self.assertFalse(st.valid_rtt(bad))


class TestRows(unittest.TestCase):

    def test_build_rows(self):
        """Every ACKed message gets a row; a resend has no rtt_log entry, so no RTT."""
        run = make_run("stress_01",
                       sent={"a": 10.0, "b": 10.5, "c": 11.0},
                       acked={"a": 10.05, "b": 13.0},
                       rtt_log=[("a", 300, 20.0)],
                       sizes={"a": 300, "b": 310, "c": 320})
        rows = st.build_rows([run], t0=10.0)
        self.assertEqual(len(rows), 2)  # "c" was never ACKed
        client, msg_id, packet_bytes, t_send, t_ack, rtt_ms = rows[0]
        self.assertEqual((client, msg_id, packet_bytes), ("stress_01", "a", 300))
        self.assertAlmostEqual(t_send, 0.0)
        self.assertAlmostEqual(t_ack, 0.02)  # from rtt_ms, not from the later ack event
        self.assertEqual(rtt_ms, 20.0)
        self.assertEqual(rows[1][1:3], ("b", 310))
        self.assertIsNone(rows[1][5])
        self.assertAlmostEqual(rows[1][4], 3.0)
        self.assertEqual(run.retransmitted, 1)

    def test_build_rows_bad_rtt_log_entries(self):
        """The first valid entry wins; an invalid RTT gives an empty rtt_ms, not a resend."""
        run = make_run("stress_01", sent={"a": 0.0, "b": 0.0}, acked={"a": 0.1, "b": 0.2},
                       rtt_log=[("a", 300, 10.0), ("a", 300, 99.0), ("b", 300, math.nan)],
                       sizes={"a": 300, "b": 300})
        with self.assertLogs(st.log, level="WARNING") as logs:
            rows = st.build_rows([run], t0=0.0)
            st.build_rows([run], t0=0.0)  # a second call must not count twice
        self.assertEqual([(r[1], r[5]) for r in rows], [("a", 10.0), ("b", None)])
        self.assertEqual(run.retransmitted, 0)
        self.assertTrue(any("repeated" in line for line in logs.output))
        self.assertTrue(any("invalid RTT" in line for line in logs.output))

    def test_build_rows_skips_unknown_size(self):
        """An ACKed message with neither an RTT entry nor a recorded size is left out."""
        run = make_run("stress_01", sent={"a": 0.0}, acked={"a": 0.5}, rtt_log=[])
        with self.assertLogs(st.log, level="WARNING"):
            self.assertEqual(st.build_rows([run], t0=0.0), [])

    def test_build_e2e_rows(self):
        """A delivery counts once; own messages and unknown msg_ids are ignored."""
        alice = make_run("stress_01", sent={"m1": 1.0}, acked={}, rtt_log=[])
        bob = make_run("stress_02", sent={"m2": 2.0}, acked={}, rtt_log=[])
        bob.received = [("m1", 1.004), ("m1", 1.009), ("zz", 1.5)]
        alice.received = [("m1", 1.001), ("m2", 2.010)]
        rows = st.build_e2e_rows([alice, bob], t0=1.0)
        self.assertEqual([(r[0], r[1], r[2]) for r in rows],
                         [("stress_01", "stress_02", "m1"), ("stress_02", "stress_01", "m2")])
        self.assertAlmostEqual(rows[0][5], 4.0)
        self.assertAlmostEqual(rows[1][5], 10.0)

    def test_handle_event(self):
        """Events update the client counters; ack and not_delivered close a pending msg_id."""
        run = st.ClientRun("stress_01")
        pending = {"a", "b"}
        self.assertTrue(st.handle_event(run, ("ack", "a"), pending))
        first_ack = run.acked["a"]
        self.assertFalse(st.handle_event(run, ("ack", "a"), pending))
        self.assertEqual(run.acked["a"], first_ack)  # a late duplicate keeps the first time
        self.assertFalse(st.handle_event(run, ("not_delivered", "x"), pending))
        self.assertTrue(st.handle_event(run, ("not_delivered", "b"), pending))
        self.assertEqual(run.undelivered, 1)
        self.assertEqual(pending, set())
        st.handle_event(run, ("message", {"msg_id": "m1"}), pending)
        st.handle_event(run, ("status", "KICKED", "logged in elsewhere"), pending)
        st.handle_event(run, ("disconnected", "closed"), pending)
        self.assertEqual([msg_id for msg_id, _ in run.received], ["m1"])
        self.assertTrue(run.kicked)
        self.assertEqual(run.disconnects, 1)

    def test_summarize(self):
        """Throughput counts every ACKed row; RTT statistics skip rows without an RTT."""
        run = make_run("stress_01", sent={"a": 0.0, "b": 0.0, "c": 0.0},
                       acked={"a": 0.0, "b": 0.0}, rtt_log=[])
        rows = [("stress_01", "a", 500, 0.0, 0.5, 10.0),
                ("stress_01", "b", 500, 0.5, 1.0, None)]
        summary = st.summarize([run], rows, [], wall_sec=2.0)
        self.assertEqual((summary["sent"], summary["acked"], summary["lost"]), (3, 2, 1))
        self.assertEqual(summary["rtt_samples"], 1)
        self.assertEqual(summary["mean_rtt"], 10.0)
        self.assertEqual(summary["acked_bytes"], 1000)
        self.assertAlmostEqual(summary["throughput_bps"], 8000.0)  # 1000 B x 8 / 1 s

    def test_summarize_login_time(self):
        """Login statistics use only the clients that logged in."""
        runs = [st.ClientRun(st.make_username(i)) for i in range(1, 4)]
        runs[0].login_ms, runs[1].login_ms = 100.0, 300.0  # runs[2] never logged in
        summary = st.summarize(runs, [], [], wall_sec=1.0)
        self.assertEqual(summary["login_samples"], 2)
        self.assertEqual((summary["mean_login"], summary["p95_login"], summary["max_login"]),
                         (200.0, 300.0, 300.0))

    def test_log_summary_login_line(self):
        """The login line lists the modes that succeeded and is left out if nobody logged in."""
        cfg = SimpleNamespace(mode=st.MODE_STOPWAIT, clients=2, messages=1, size=10, interval=0.0)
        runs = [st.ClientRun("stress_01"), st.ClientRun("stress_02")]
        for run, mode, login_ms in zip(runs, ("register", "login"), (100.0, 300.0)):
            run.logged_in, run.login_mode, run.login_ms = True, mode, login_ms
        with self.assertLogs(st.log, level="INFO") as logs:
            st.log_summary(cfg, runs, st.summarize(runs, [], [], 1.0), None)
        login_lines = [line for line in logs.output if "login time" in line]
        self.assertEqual(len(login_lines), 1)
        self.assertIn("(2 clients, login/register)", login_lines[0])
        idle = [st.ClientRun("stress_01")]
        with self.assertLogs(st.log, level="INFO") as logs:
            st.log_summary(cfg, idle, st.summarize(idle, [], [], 1.0), None)
        self.assertFalse(any("login time" in line for line in logs.output))

    def test_log_summary_interval(self):
        """With --interval the schedule is logged and U_sender is left out."""
        runs = [st.ClientRun("stress_01")]
        rows = [("stress_01", "m0", 300, 0.0, 0.01, 10.0)]
        summary = st.summarize(runs, rows, [], 1.0)
        link_bps = 100 * st.BITS_PER_MEGABIT
        for interval, expect_rdt in ((0.0, True), (10.0, False)):
            cfg = SimpleNamespace(mode=st.MODE_STOPWAIT, clients=50, messages=6, size=100,
                                  interval=interval)
            with self.subTest(interval=interval), self.assertLogs(st.log, level="INFO") as logs:
                st.log_summary(cfg, runs, summary, link_bps)
            text = "\n".join(logs.output)
            self.assertEqual("RDT 3.0" in text, expect_rdt)
            self.assertEqual("5.00 messages/s offered" in text, not expect_rdt)

    def test_summarize_edge_cases(self):
        """No rows and a zero elapsed time give zero throughput instead of an error."""
        empty = st.summarize([], [], [], wall_sec=0.0)
        self.assertEqual((empty["sent"], empty["throughput_bps"]), (0, 0.0))
        self.assertIsNone(empty["mean_rtt"])
        self.assertIsNone(empty["mean_login"])
        same_time = [("stress_01", "a", 500, 1.0, 1.0, 0.0)]
        self.assertEqual(st.summarize([], same_time, [], 1.0)["throughput_bps"], 0.0)

    def test_write_csv(self):
        """Floats use the given decimals and None is written as an empty field."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "out.csv")
            st.write_csv(path, st.CSV_HEADER,
                         [("stress_01", "a", 300, 0.1234567, 0.2, None)], {3: 3, 4: 3, 5: 2})
            with open(path, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        self.assertEqual(lines[0], ",".join(st.CSV_HEADER))
        self.assertEqual(lines[1], "stress_01,a,300,0.123,0.200,")


@unittest.skipIf(pr is None, "matplotlib is not installed")
class TestPlotResults(unittest.TestCase):

    def setUp(self):
        """Create a temporary results folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def write(self, name, rows):
        """Write an RTT CSV with stress_test.write_csv and return its path."""
        path = os.path.join(self.dir, name)
        st.write_csv(path, st.CSV_HEADER, rows, st.CSV_FLOAT_DIGITS)
        return path

    def test_load_csv_round_trip(self):
        """A CSV written by stress_test.py loads back; an empty rtt_ms becomes None."""
        path = self.write("e3_stopwait.csv", [("stress_01", "a", 300, 0.0, 0.01, 10.0),
                                              ("stress_02", "b", 320, 0.1, 2.0, None)])
        rows = pr.load_csv(path)
        self.assertEqual(rows[0], ("stress_01", 300, 0.0, 0.01, 10.0))
        self.assertIsNone(rows[1][4])

    def test_load_csv_rejects_bad_files(self):
        """Missing columns, no rows or a negative RTT raise ValueError."""
        bad_header = os.path.join(self.dir, "bad.csv")
        with open(bad_header, "w", encoding="utf-8") as handle:
            handle.write("client,msg_id\nstress_01,a\n")
        cases = [bad_header, self.write("empty.csv", []),
                 self.write("neg.csv", [("stress_01", "a", 300, 0.0, 0.01, -1.0)])]
        for path in cases:
            with self.subTest(path=os.path.basename(path)):
                with self.assertRaises(ValueError):
                    pr.load_csv(path)

    def test_compute_metrics(self):
        """Throughput uses all rows; RTT and U_sender use only rows with an RTT."""
        rows = [("stress_01", 1250, 0.0, 0.5, 9.0), ("stress_02", 1250, 0.5, 1.0, None)]
        m = pr.compute_metrics(rows, [4.0, 6.0], link_bps=10_000_000)
        self.assertEqual((m["messages"], m["clients"]), (2, 2))
        self.assertEqual(m["mean_rtt_ms"], 9.0)
        self.assertAlmostEqual(m["throughput_bps"], 20_000.0)  # 2500 B x 8 / 1 s
        self.assertAlmostEqual(m["d_trans_ms"], 1.0)
        self.assertAlmostEqual(m["u_sender"], 0.1)
        self.assertEqual(m["mean_e2e_ms"], 5.0)

    def test_compute_metrics_without_util(self):
        """Pipeline runs and runs without any RTT value get no U_sender."""
        rows = [("stress_01", 1250, 0.0, 0.5, 9.0)]
        self.assertIsNone(pr.compute_metrics(rows, [], 10_000_000, with_util=False)["u_sender"])
        no_rtt = [("stress_01", 1250, 0.0, 0.5, None)]
        m = pr.compute_metrics(no_rtt, [], 10_000_000)
        self.assertIsNone(m["mean_rtt_ms"])
        self.assertIsNone(m["u_sender"])

    def test_find_series_numeric_order(self):
        """E1 files are ordered by client count, not alphabetically; other names are ignored."""
        for name in ("e1_clients_10.csv", "e1_clients_5.csv", "e1_clients_50.csv",
                     "e1_clients_5_e2e.csv", "e1_clients_x.csv", "e2_size_50.csv"):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8"):
                pass
        found = pr.find_series(self.dir, "e1_clients")
        self.assertEqual([number for number, _ in found], [5, 10, 50])

    def test_e4_diff_row(self):
        """The E4 table difference row is lan minus localhost; missing values stay empty."""
        local = {"mean_rtt_ms": 10.0, "p95_rtt_ms": 12.0, "max_rtt_ms": 20.0,
                 "mean_e2e_ms": None, "p95_e2e_ms": None, "throughput_bps": 2_000_000.0}
        lan = dict(local, mean_rtt_ms=14.5, mean_e2e_ms=8.0, throughput_bps=1_500_000.0)
        row = pr.e4_diff_row(lan, local)
        self.assertEqual(row[0], "lan - localhost")
        self.assertEqual(row[1], "4.500")
        self.assertEqual(row[4], "")
        self.assertEqual(row[6], "-0.500")

    def test_main_writes_figures_and_tables(self):
        """With E1-E4 CSVs present, main() writes the three figures and both tables."""
        def rows(n_clients):
            """Return one RTT row per client, 10 ms apart."""
            return [(st.make_username(i + 1), f"m{i}", 300, i * 0.01, i * 0.01 + 0.01, 10.0)
                    for i in range(n_clients)]
        names = ["e1_clients_1.csv", "e1_clients_5.csv", "e2_size_50.csv", "e2_size_200.csv",
                 "e3_stopwait.csv", "e3_pipeline.csv", "e4_localhost.csv", "e4_lan.csv"]
        for name in names:
            self.write(name, rows(5 if name == "e1_clients_5.csv" else 1))
        with mock.patch.object(pr.logging, "basicConfig"):
            self.assertEqual(pr.main(["--results", self.dir, "--link-mbps", "100"]), 0)
        for name in (pr.FIG_LATENCY, pr.FIG_THROUGHPUT_UTIL, pr.FIG_STOPWAIT_PIPELINE,
                     pr.TABLE_E4, pr.TABLE_METRICS):
            with self.subTest(output=name):
                self.assertGreater(os.path.getsize(os.path.join(self.dir, name)), 0)

    def test_main_without_link_speed(self):
        """Without --link-mbps the E2 figure has only the throughput panel and no U_sender."""
        rows = [(st.make_username(1), "m0", 300, 0.0, 0.01, 10.0)]
        for name in ("e2_size_50.csv", "e2_size_200.csv"):
            self.write(name, rows)
        with mock.patch.object(pr.logging, "basicConfig"):
            self.assertEqual(pr.main(["--results", self.dir]), 0)
        self.assertGreater(os.path.getsize(os.path.join(self.dir, pr.FIG_THROUGHPUT_UTIL)), 0)
        with open(os.path.join(self.dir, pr.TABLE_METRICS), encoding="utf-8") as handle:
            table = list(csv.DictReader(handle))
        self.assertEqual([row["u_sender"] for row in table], ["", ""])

    def test_main_without_csv_files(self):
        """An empty results folder writes nothing and returns 1."""
        with mock.patch.object(pr.logging, "basicConfig"):
            with self.assertLogs(pr.log, level="WARNING"):
                self.assertEqual(pr.main(["--results", self.dir]), 1)
        self.assertEqual(os.listdir(self.dir), [])


if __name__ == "__main__":
    unittest.main()

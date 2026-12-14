"""Draw the three performance figures from results/*.csv (RDT 3.0 metrics).

Owner: Group 1 (Nurevşan Çiftçi & Muhammed Talha Akın) - GOREVLER.md task 1D.
Outputs: results/fig_latency.png, results/fig_throughput_util.png,
         results/fig_stopwait_vs_pipeline.png, results/table_e4.csv, results/table_metrics.csv

L = packet_bytes x 8,  D_trans = L / R,  U_sender = D_trans / (RTT + D_trans) (stop-and-wait),
Throughput = ACKed bytes x 8 / (last t_ack - first t_send)
Every ACKed message counts in throughput; retransmitted ones (empty rtt_ms) are left out of
the RTT statistics and U_sender.

Input files are written by tools/stress_test.py: the RTT CSV (client, msg_id, packet_bytes,
t_send, t_ack, rtt_ms) and, if present, its <name>_e2e.csv with end-to-end latencies
(send to the receiving client's event queue; the 0-50 ms GUI polling step is not included).
Expected RTT CSV names inside --results:
    E1  e1_clients_<N>.csv      N = 1, 5, 10, 20, 50      -> fig_latency.png
    E2  e2_size_<S>.csv         S = 50, 200, 500, 1000    -> fig_throughput_util.png
    E3  e3_stopwait.csv, e3_pipeline.csv                  -> fig_stopwait_vs_pipeline.png
    E4  e4_localhost.csv, e4_lan.csv                      -> table_e4.csv

Usage:
    python tools/plot_results.py --results results --link-mbps 100
"""

import argparse
import csv
import glob
import logging
import math
import os
import re
import sys

import matplotlib

matplotlib.use("Agg")  # render to files only; no display is needed
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from stress_test import (  # noqa: E402
    BITS_PER_BYTE, BITS_PER_MEGABIT, CSV_HEADER, E2E_HEADER, LOG_LEVELS, MODE_PIPELINE,
    MODE_STOPWAIT, describe, e2e_path, rdt_metrics,
)

log = logging.getLogger(__name__)

# Phase 1 section 3.1.4: p95 end-to-end latency below 100 ms with up to 50 clients.
LATENCY_TARGET_MS = 100.0
PERCENT = 100.0
FIGURE_DPI = 150
FIG_LATENCY = "fig_latency.png"
FIG_THROUGHPUT_UTIL = "fig_throughput_util.png"
FIG_STOPWAIT_PIPELINE = "fig_stopwait_vs_pipeline.png"
TABLE_E4 = "table_e4.csv"
TABLE_METRICS = "table_metrics.csv"
FIG_SIZE_WIDE = (7, 4.5)
FIG_SIZE_NARROW = (5.5, 4.5)
FIG_SIZE_TWO_PANEL = (10, 4.5)
BAR_HEADROOM = 1.1  # extra space above the tallest bar, as a factor of the y-axis top
GRID_ALPHA = 0.3
MODE_COLORS = {MODE_STOPWAIT: "tab:blue", MODE_PIPELINE: "tab:green"}
E4_SETUPS = ("localhost", "lan")
E4_HEADER = ("setup", "mean_rtt_ms", "p95_rtt_ms", "max_rtt_ms", "mean_e2e_ms", "p95_e2e_ms",
             "throughput_mbps")
METRICS_HEADER = ("experiment", "clients", "messages", "mean_packet_bytes", "mean_rtt_ms",
                  "p95_rtt_ms", "max_rtt_ms", "mean_e2e_ms", "p95_e2e_ms", "elapsed_s",
                  "throughput_mbps", "d_trans_ms", "u_sender")


def read_rows(path, header):
    """Read a CSV written by stress_test.py and return its records; check the header first."""
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = set(header) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: missing CSV columns {sorted(missing)}")
        return list(reader)


def load_csv(path):
    """Return (client, packet_bytes, t_send, t_ack, rtt_ms) tuples; empty rtt_ms becomes None."""
    rows = []
    for rec in read_rows(path, CSV_HEADER):
        rtt_ms = float(rec["rtt_ms"]) if rec["rtt_ms"].strip() else None
        row = (rec["client"], int(rec["packet_bytes"]), float(rec["t_send"]),
               float(rec["t_ack"]), rtt_ms)
        if (not all(math.isfinite(v) for v in row[1:4]) or row[1] <= 0
                or (rtt_ms is not None and (not math.isfinite(rtt_ms) or rtt_ms < 0))):
            raise ValueError(f"{path}: invalid value in row {len(rows) + 2}")
        rows.append(row)
    if not rows:
        raise ValueError(f"{path}: no data rows")
    return rows


def load_e2e(path):
    """Return the latency_ms values of an end-to-end CSV, or [] if the file does not exist."""
    if not os.path.isfile(path):
        return []
    values = [float(rec["latency_ms"]) for rec in read_rows(path, E2E_HEADER)]
    if not all(math.isfinite(v) and v >= 0 for v in values):
        raise ValueError(f"{path}: invalid latency value")
    return values


def compute_metrics(rows, e2e, link_bps=None, with_util=True):
    """Return RTT, end-to-end and throughput statistics; D_trans and U_sender if requested.

    Throughput uses every ACKed row; RTT statistics use only rows with an rtt_ms value.
    """
    mean_rtt, p95_rtt, max_rtt = describe([row[4] for row in rows if row[4] is not None])
    acked_bytes = sum(row[1] for row in rows)
    elapsed = max(row[3] for row in rows) - min(row[2] for row in rows)
    mean_bytes = acked_bytes / len(rows)
    mean_e2e, p95_e2e, _ = describe(e2e)
    metrics = {
        "messages": len(rows), "clients": len({row[0] for row in rows}),
        "mean_packet_bytes": mean_bytes, "mean_rtt_ms": mean_rtt,
        "p95_rtt_ms": p95_rtt, "max_rtt_ms": max_rtt,
        "mean_e2e_ms": mean_e2e, "p95_e2e_ms": p95_e2e, "elapsed_sec": elapsed,
        "throughput_bps": acked_bytes * BITS_PER_BYTE / elapsed if elapsed > 0 else 0.0,
        "d_trans_ms": None, "u_sender": None,
    }
    if link_bps and with_util and mean_rtt is not None:
        metrics["d_trans_ms"], metrics["u_sender"] = rdt_metrics(mean_bytes, mean_rtt, link_bps)
    return metrics


def find_series(results_dir, prefix):
    """Return [(number, path)] for results_dir/<prefix>_<number>.csv, sorted by number."""
    pattern = re.compile(rf"^{re.escape(prefix)}_(\d+)\.csv$")
    found = []
    for path in glob.glob(os.path.join(glob.escape(results_dir), f"{prefix}_*.csv")):
        match = pattern.match(os.path.basename(path))
        if match:
            found.append((int(match.group(1)), path))
    return sorted(found)


def existing(results_dir, names):
    """Return [(name, path)] for each results_dir/<name>.csv that exists."""
    paths = [(name, os.path.join(results_dir, f"{name}.csv")) for name in names]
    return [(name, path) for name, path in paths if os.path.isfile(path)]


def load_group(paths, link_bps, util_keys=None):
    """Load [(key, path)] and return [(key, metrics)], skipping unreadable files."""
    result = []
    for key, path in paths:
        try:
            with_util = util_keys is None or key in util_keys
            result.append((key, compute_metrics(load_csv(path), load_e2e(e2e_path(path)),
                                                link_bps, with_util)))
        except (OSError, ValueError, KeyError, csv.Error) as exc:
            log.error("skipping %s: %s", path, exc)
    return result


def save_figure(fig, results_dir, name):
    """Save a figure into results_dir and log its path."""
    out = os.path.join(results_dir, name)
    fig.tight_layout()
    fig.savefig(out, dpi=FIGURE_DPI)
    plt.close(fig)
    log.info("wrote %s", out)


def nan_if_none(value):
    """Return value, or NaN if it is None, so matplotlib leaves a gap instead of failing."""
    return math.nan if value is None else value


def plot_latency(series, results_dir):
    """Plot Figure 1 (E1): RTT and end-to-end latency versus client count, 100 ms target line."""
    xs = [n for n, _ in series]
    fig, ax = plt.subplots(figsize=FIG_SIZE_WIDE)
    ax.plot(xs, [nan_if_none(m["mean_rtt_ms"]) for _, m in series], marker="o",
            label="Mean RTT (send to ACK)")
    ax.plot(xs, [nan_if_none(m["p95_rtt_ms"]) for _, m in series], marker="s",
            label="p95 RTT (send to ACK)")
    e2e = [(n, m["p95_e2e_ms"]) for n, m in series if m["p95_e2e_ms"] is not None]
    if e2e:
        ax.plot([n for n, _ in e2e], [v for _, v in e2e], marker="^",
                label="p95 end-to-end (send to receiver, no GUI polling)")
    ax.axhline(LATENCY_TARGET_MS, linestyle="--", color="red",
               label=f"{LATENCY_TARGET_MS:.0f} ms target (p95 end-to-end)")
    ax.set_xlabel("Number of clients")
    ax.set_ylabel("Latency (ms)")
    ax.set_title("E1: latency vs number of clients (stop-and-wait)")
    ax.set_xticks(xs)
    ax.grid(True, alpha=GRID_ALPHA)
    ax.legend()
    save_figure(fig, results_dir, FIG_LATENCY)


def plot_throughput_util(series, results_dir, with_util):
    """Plot Figure 2 (E2): throughput and, if a link speed is given, U_sender vs message size.

    The two values are drawn in separate panels: with a fixed client count they grow in
    proportion, so on twin axes one curve would hide the other.
    """
    xs = [n for n, _ in series]
    if with_util:
        fig, (ax, ax_util) = plt.subplots(1, 2, figsize=FIG_SIZE_TWO_PANEL)
    else:
        fig, ax = plt.subplots(figsize=FIG_SIZE_WIDE)
    ax.plot(xs, [m["throughput_bps"] / BITS_PER_MEGABIT for _, m in series],
            marker="o", color="tab:blue")
    ax.set_xlabel("Message size (characters)")
    ax.set_ylabel("Throughput (Mbit/s)")
    ax.set_xticks(xs)
    ax.grid(True, alpha=GRID_ALPHA)
    if with_util:
        ax.set_title("Throughput")
        ax_util.plot(xs, [nan_if_none(m["u_sender"]) * PERCENT for _, m in series],
                     marker="s", color="tab:orange")
        ax_util.set_xlabel("Message size (characters)")
        ax_util.set_ylabel("Sender utilization U_sender (%)")
        ax_util.set_title("Sender utilization")
        ax_util.set_xticks(xs)
        ax_util.grid(True, alpha=GRID_ALPHA)
        fig.suptitle("E2: throughput and sender utilization vs message size (stop-and-wait)")
    else:
        ax.set_title("E2: throughput vs message size (stop-and-wait)")
    save_figure(fig, results_dir, FIG_THROUGHPUT_UTIL)


def plot_stopwait_vs_pipeline(by_mode, results_dir):
    """Plot Figure 3 (E3): throughput bar chart of stop-and-wait versus pipeline."""
    modes = [mode for mode in (MODE_STOPWAIT, MODE_PIPELINE) if mode in by_mode]
    fig, ax = plt.subplots(figsize=FIG_SIZE_NARROW)
    bars = ax.bar(modes, [by_mode[mode]["throughput_bps"] / BITS_PER_MEGABIT for mode in modes],
                  color=[MODE_COLORS[mode] for mode in modes])
    ax.bar_label(bars, fmt="%.3f")
    ax.set_ylim(top=ax.get_ylim()[1] * BAR_HEADROOM)  # room for the value labels
    ax.set_xlabel("Sending mode")
    ax.set_ylabel("Throughput (Mbit/s)")
    ax.set_title("E3: stop-and-wait vs pipeline")
    ax.grid(True, axis="y", alpha=GRID_ALPHA)
    save_figure(fig, results_dir, FIG_STOPWAIT_PIPELINE)


def fmt(value, digits=3):
    """Format a number with fixed decimals, or return "" for None."""
    return "" if value is None else f"{value:.{digits}f}"


def diff(a, b):
    """Return a - b, or None if either value is None."""
    return None if a is None or b is None else a - b


def write_table(path, header, table_rows):
    """Write a small CSV table and log its path."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(table_rows)
    log.info("wrote %s", path)


def e4_row(name, m):
    """Return one table_e4.csv row (times in ms, throughput in Mbit/s)."""
    return [name, fmt(m["mean_rtt_ms"]), fmt(m["p95_rtt_ms"]), fmt(m["max_rtt_ms"]),
            fmt(m["mean_e2e_ms"]), fmt(m["p95_e2e_ms"]),
            fmt(m["throughput_bps"] / BITS_PER_MEGABIT)]


def e4_diff_row(lan, local):
    """Return the "lan - localhost" difference row of table_e4.csv."""
    keys = ("mean_rtt_ms", "p95_rtt_ms", "max_rtt_ms", "mean_e2e_ms", "p95_e2e_ms")
    return (["lan - localhost"] + [fmt(diff(lan[k], local[k])) for k in keys]
            + [fmt((lan["throughput_bps"] - local["throughput_bps"]) / BITS_PER_MEGABIT)])


def metrics_row(label, m):
    """Return one table_metrics.csv row (times in ms, throughput in Mbit/s, U_sender as ratio)."""
    return [label, m["clients"], m["messages"], fmt(m["mean_packet_bytes"], 1),
            fmt(m["mean_rtt_ms"]), fmt(m["p95_rtt_ms"]), fmt(m["max_rtt_ms"]),
            fmt(m["mean_e2e_ms"]), fmt(m["p95_e2e_ms"]), fmt(m["elapsed_sec"]),
            fmt(m["throughput_bps"] / BITS_PER_MEGABIT), fmt(m["d_trans_ms"], 5),
            fmt(m["u_sender"], 6)]


def parse_args(argv=None):
    """Parse the command line."""
    parser = argparse.ArgumentParser(description="RelayHub performance figures")
    parser.add_argument("--results", default="results", help="folder with the CSV files")
    parser.add_argument("--link-mbps", type=float, default=None,
                        help="link speed R in Mbit/s (needed for D_trans and U_sender)")
    parser.add_argument("--log-level", type=str.upper, default="INFO", choices=LOG_LEVELS,
                        help="logging level")
    args = parser.parse_args(argv)
    if args.link_mbps is not None and not (math.isfinite(args.link_mbps) and args.link_mbps > 0):
        parser.error("--link-mbps must be a positive number")
    return args


def main(argv=None):
    """Write every figure and table whose input CSVs exist; return 0 if anything was written."""
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(levelname)s %(message)s")
    link_bps = args.link_mbps * BITS_PER_MEGABIT if args.link_mbps else None
    table = []

    e1 = load_group(find_series(args.results, "e1_clients"), link_bps)
    for n, m in e1:
        if n != m["clients"]:
            log.warning("E1: e1_clients_%d.csv contains %d clients", n, m["clients"])
    if e1:
        plot_latency(e1, args.results)
        table += [metrics_row(f"E1 clients={n}", m) for n, m in e1]
    else:
        log.warning("E1: no e1_clients_<N>.csv found, skipping %s", FIG_LATENCY)

    e2 = load_group(find_series(args.results, "e2_size"), link_bps)
    if e2:
        if link_bps is None:
            log.warning("E2: no --link-mbps given, U_sender is not drawn")
        plot_throughput_util(e2, args.results, link_bps is not None)
        table += [metrics_row(f"E2 size={n}", m) for n, m in e2]
    else:
        log.warning("E2: no e2_size_<S>.csv found, skipping %s", FIG_THROUGHPUT_UTIL)

    e3 = load_group(existing(args.results, [f"e3_{mode}" for mode in MODE_COLORS]), link_bps,
                    util_keys={f"e3_{MODE_STOPWAIT}"})
    e3 = {name[len("e3_"):]: m for name, m in e3}
    if len(e3) == 1:
        log.warning("E3: only %s found; the bar chart shows a single mode", list(e3))
    if e3:
        plot_stopwait_vs_pipeline(e3, args.results)
        table += [metrics_row(f"E3 {mode}", m) for mode, m in e3.items()]
    else:
        log.warning("E3: no e3_stopwait.csv / e3_pipeline.csv found, skipping %s",
                    FIG_STOPWAIT_PIPELINE)

    e4 = load_group(existing(args.results, [f"e4_{setup}" for setup in E4_SETUPS]), link_bps)
    e4 = {name[len("e4_"):]: m for name, m in e4}
    if e4:
        e4_rows = [e4_row(name, m) for name, m in e4.items()]
        if len(e4) == len(E4_SETUPS):
            e4_rows.append(e4_diff_row(e4["lan"], e4["localhost"]))
        else:
            log.warning("E4: only %s found, no difference row", list(e4))
        write_table(os.path.join(args.results, TABLE_E4), E4_HEADER, e4_rows)
        table += [metrics_row(f"E4 {name}", m) for name, m in e4.items()]
    else:
        log.warning("E4: no e4_localhost.csv / e4_lan.csv found, skipping %s", TABLE_E4)

    if table:
        write_table(os.path.join(args.results, TABLE_METRICS), METRICS_HEADER, table)
    return 0 if table else 1


if __name__ == "__main__":
    sys.exit(main())

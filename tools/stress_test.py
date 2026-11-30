"""Headless load test: N clients x M messages, records RTT per message to CSV.

Owner: Group 1 (Nurevşan Çiftçi & Muhammed Talha Akın) - GOREVLER.md task 1C.
Start the server with --test-mode first.

Usage:
    python tools/stress_test.py --host 127.0.0.1 --port 5000 --clients 10 --messages 100 \
        --size 200 --mode stopwait --out results/stopwait_10.csv [--db chat.db]
"""

import argparse
import csv
import os
import queue
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client_net import ClientConnection  # noqa: E402


def main():
    raise NotImplementedError("Group 1")


if __name__ == "__main__":
    main()
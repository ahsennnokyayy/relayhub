# RelayHub — Simple Chat Application (COME413 Computer Networks, Group 10)

Real-time LAN chat application: multithreaded Python TCP server, Tkinter GUI client, SQLite storage.

> **Status:** Phase 2 in progress. This README is completed by Group 5 (see GOREVLER.md task 5C).

## Documents
- [PROTOKOL.md](PROTOKOL.md) — packet format, status codes, module interfaces (the team contract)
- [GOREVLER.md](GOREVLER.md) — tasks, groups, timeline
- [GITHUB_REHBERI.md](GITHUB_REHBERI.md) — how to clone, branch, commit and open a pull request

## Quick start (will work once all modules are implemented)
**Easiest (Windows):** download the repo (**Code → Download ZIP**), unzip, then double-click:

| File | What it does |
|---|---|
| `demo_baslat.bat` | Server + 3 chat windows on one PC (for the demo) |
| `sunucuyu_baslat.bat` | Start the server |
| `istemciyi_baslat.bat` | Open a chat window |
| `testleri_calistir.bat` | Run all unit tests |

Requires Python 3.11+ ("Add Python to PATH" ticked during install). No Python? Use the `.exe` files under **Releases** (from 15 December).

**Command line:**
```
python server.py --port 5000
python client.py --host 127.0.0.1 --user ayse
python -m unittest discover tests -v
```

## Modules
| File | Owner |
|---|---|
| protocol.py, security.py | Group 2 |
| database.py, tools/stress_test.py, tools/plot_results.py | Group 1 |
| reliability.py, client_net.py | Group 3 |
| server.py | Group 4 |
| client.py, README.md | Group 5 |
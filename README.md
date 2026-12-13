# RelayHub — Simple Chat Application (COME413 Computer Networks, Group 10)

Real-time LAN chat application: multithreaded Python TCP server, Tkinter GUI client, SQLite storage.

## Documents
- [PROTOKOL.md](PROTOKOL.md) — packet format, status codes, module interfaces (the team contract)
- [GOREVLER.md](GOREVLER.md) — tasks, groups, timeline
- [GITHUB_REHBERI.md](GITHUB_REHBERI.md) — how to clone, branch, commit and open a pull request

## 1. Requirements & installation
1. Install **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/). During setup, tick
   **"Add Python to PATH"** — this lets the `.bat` launchers below find Python automatically.
2. Clone the repository (or use **Code → Download ZIP** on GitHub and unzip it):
   ```
   git clone https://github.com/ahsennnokyayy/relayhub.git
   cd relayhub
   ```
3. Install the optional dependency used only by Group 1's result charts (`tools/plot_results.py`).
   The server and the client themselves use only the Python standard library, so this step can be
   skipped if you only want to chat:
   ```
   pip install -r requirements.txt
   ```

## 2. Quick start (Windows `.bat` launchers)
The easiest way to try RelayHub on Windows is to double-click one of these files:

| File | What it does |
|---|---|
| `demo_baslat.bat` | Starts the server and 3 chat windows (`ali`, `ayse`, `mehmet`) on one PC — ideal for a quick demo |
| `sunucuyu_baslat.bat` | Starts the server only |
| `istemciyi_baslat.bat` | Opens one chat window (you choose the username and server IP) |
| `testleri_calistir.bat` | Runs the full unit test suite |

No Python installed? From **Releases** (available from **15 December**, tag `v1.0`), download
`RelayHub.exe` (client) and `RelayHub-Server.exe` (server) and double-click them directly — no
installation needed.

> **Windows SmartScreen note:** because these `.exe` files are not code-signed, Windows may show
> *"Windows protected your PC"* the first time you run them. Click **More info**, then
> **Run anyway**. This is expected for a student project and is safe for files you built yourself
> or downloaded from this repository's own Releases page.

### Command line (all platforms)
```
python server.py --port 5000 --admin ali
python client.py --host 127.0.0.1 --user ayse
python -m unittest discover tests -v
```
`client.py` accepts `--host`, `--port` and `--user` to pre-fill the login form; the password is
always typed into the window itself and is never passed on the command line.

## 3. Starting the server
Run the server on the PC that will host the chat:
```
python server.py --port 5000
```
To assign an initial administrator (see section 5), pass `--admin <username>`:
```
python server.py --port 5000 --admin ali
```
or double-click `sunucuyu_baslat.bat`. The server prints the LAN IP address other computers should
connect to, and keeps running until you press **Ctrl+C**.

### Opening the port in Windows Defender Firewall
On the server's PC, other computers on the same network can only reach it once an inbound rule
allows TCP port 5000 **and** the active network profile is set to **Private**:

1. **Set the network profile to Private:** Windows usually marks newly joined Wi-Fi networks and
   mobile hotspots as **Public**, which blocks incoming connections when the rule only allows
   Private networks. Open **Settings → Network & internet → Wi-Fi** (click your active network)
   and set **Network profile type** to **Private**.
2. Open **Windows Defender Firewall with Advanced Security** (search for it in the Start menu).
3. Click **Inbound Rules → New Rule...**
4. Choose **Port**, then **Next**.
5. Choose **TCP** and type **5000** under "Specific local ports", then **Next**.
6. Choose **Allow the connection**, then **Next**.
7. Tick **Private** only (untick **Domain** and **Public** for safety on campus/shared networks),
   then **Next**.
8. Name the rule (e.g. "RelayHub 5000") and click **Finish**.

*(Insert a screenshot of the finished rule here for the report — see section 9.)*

## 4. Starting the client & connecting over the LAN
On each computer that will join the chat:
```
python client.py
```
or double-click `istemciyi_baslat.bat`. In the login window, enter:
- **Server IP** — the LAN IP address printed by the server (e.g. `192.168.1.20`), not `127.0.0.1`,
  unless the client runs on the same PC as the server.
- **Port** — `5000` by default.
- **Username** and **Password**, then click **Register** the first time, **Login** afterwards.

All computers must be on the **same local network** (same Wi-Fi network or the same mobile
hotspot) for this to work.

## 5. Roles & access control (RBAC)
RelayHub supports three roles enforced on the server (see `PROTOKOL.md` section 3.4):

| Role | View history / `PING` / `LOGOUT` | Send general & private messages | `/kick` & `/role` commands |
|---|---|---|---|
| `viewer` | Yes | No | No |
| `user` (default) | Yes | Yes | No |
| `admin` | Yes | Yes | Yes |

- **Starting the server with an admin:** every newly registered account starts as `user`. To
  designate the first admin, start the server with `--admin`:
  ```
  python server.py --port 5000 --admin ali
  ```
- **Role display & live updates:** the client displays the signed-in user's current role in both
  the window title and the bottom status bar. When an admin changes a user's role, it takes effect
  immediately in the open session.
- **Viewer mode:** when a user's role is `viewer`, the message box and **Send** button are
  disabled (`Read-only (viewer)`). When promoted back to `user` or `admin`, they are re-enabled
  automatically. The server also enforces this rule and replies with `FORBIDDEN` if a `viewer`
  sends a chat packet directly.
- **Admin commands (typed in the chat input box):**
  - `/kick <username>` — disconnects the target user (an admin cannot kick themselves or another
    admin). The kicked user sees a dialog displaying the reason returned by the server.
  - `/role <username> <admin|user|viewer>` — updates the target user's role in SQLite and notifies
    their active session.

## 6. TLS (optional)
RelayHub can encrypt traffic with TLS 1.3. This is optional and is only needed if you want
encrypted LAN traffic for the demo or the report.

1. On the **server PC only**, create a self-signed certificate once. OpenSSL ships with
   **Git for Windows** at `C:\Program Files\Git\usr\bin\openssl.exe`:
   ```
   openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 -subj "/CN=RelayHub"
   ```
2. Start the server with TLS enabled:
   ```
   python server.py --tls --cert cert.pem --key key.pem
   ```
3. Copy **only `cert.pem`** to each client PC (for example by USB stick or a shared drive).
   `key.pem` must **never leave the server** — it is the server's private key.
4. In the client's login window, tick **"Use TLS (TLS 1.3)"** and select the copied `cert.pem` as
   the CA certificate file.

The client checks the server's certificate but not its host name, because LAN clients connect by
IP address rather than by a DNS name. `.pem` files are never committed to this public repository
(see `.gitignore`).

## 7. Running the unit tests
```
python -m unittest discover tests -v
```
or double-click `testleri_calistir.bat`. All tests should finish with `OK`. Some tests are skipped automatically when optional tools are not installed:
`test_security.TestTLS.test_handshake` (1 test, requires `openssl` on `PATH`) and
`test_tools.TestPlotResults` (8 tests, requires `matplotlib` from `requirements.txt`). Seeing
`OK (skipped=1)` or `OK (skipped=9)` is normal in those environments. The Group 5 tests for `client.py` live in `tests/test_client_logic.py` and run
headlessly — they test `ChatState`, role handling, `/kick` and `/role` command parsing, message
formatting, delivery status, offline private-chat retention, and history de-duplication without
ever opening a Tkinter window, so they also run on a server or CI machine with no display.

## 8. Troubleshooting
- **"Cannot connect" / `CONNECT_FAILED`:**
  - Check that the server is running and printed a "listening" message.
  - Check that the server's Wi-Fi/hotspot profile is set to **Private** and the Windows Defender
    Firewall inbound rule for TCP 5000 (section 3) is enabled.
  - Make sure every computer is on the **same subnet**. If campus Wi-Fi blocks peer-to-peer
    traffic between devices (common on university networks), use a phone's mobile hotspot instead
    and connect all laptops to it.
  - Double-check the server IP you typed — use the IP the server itself printed, not `127.0.0.1`,
    unless the client is on the same PC as the server.
- **Account temporarily locked (`LOCKED`):** too many wrong passwords in a row lock the account for
  **60 seconds**. Wait, then try again with the correct password.
- **Disconnected with `KICKED`:** this appears either when the same username logs in from another
  location or when an admin runs `/kick <username>`. The warning dialog displays the reason sent
  by the server.
- **`FORBIDDEN`:** your current role does not allow the requested action (for example, a `viewer`
  attempting to send a message, a non-admin running `/kick` or `/role`, or an admin trying to kick
  another admin).
- **Messages show `✗ Not delivered`:** the connection to the server was lost before the message
  could be acknowledged. Wait for the status bar to show "Connected" again (it auto-reconnects),
  then resend the message if needed.

## 9. Screenshots
The following screenshots are kept in this `README.md` and reused in the Phase 2 report
(captured during LAN Test Day, see `GOREVLER.md`):
- Login window
- General chat with 3 connected users
- A private chat
- The `⏳` / `✓` / `✗ Not delivered` delivery icons
- The status bar while reconnecting
- A login/validation error message
- Turkish characters and an emoji rendered correctly in a message
- The Windows Defender Firewall inbound rule from section 3

*(Screenshots are stored in the shared Google Drive folder `LAN-Test-Sonuclari` and are inserted
here before the final report delivery.)*

## 10. Module ownership
| File | Owner |
|---|---|
| protocol.py, security.py | Group 2 |
| database.py, tools/stress_test.py, tools/plot_results.py | Group 1 |
| reliability.py, client_net.py | Group 3 |
| server.py | Group 4 |
| client.py, README.md | Group 5 |

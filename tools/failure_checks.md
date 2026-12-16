# Failure Scenario Checks (R3–R6)

Owner: Group 3 (Ece Sude Öztürk & Rana Kaplan) — GOREVLER.md task 3D.
Times come from server.log and the client event timestamps.

Setup used (R3–R6): one Mac, server and three clients on localhost (127.0.0.1), port 5001 (macOS reserves 5000), TLS off, Python 3.9.6, date = 2026-12-16. The clients were run with a console front end that uses the same `ClientConnection` class as the GUI (not part of the repository), so the ✓/✗ icons were checked as ACK / NOT_DELIVERED events. R3: the Wi-Fi loss was simulated by suspending client B's process (`kill -STOP`), because all clients ran on one computer.

Timing notes
- Heartbeat: client PING every 15 s; server drops a connection after 45 s without any packet. Measured from the moment Wi-Fi is cut, the drop therefore happens 30–45 s later.
- The server.log line `Idle timeout for user=X ... after N s` shows the time since the user *connected*, not the silence time. Take the drop time from the log timestamp minus the stopwatch/clock time of the Wi-Fi cut.
- Reconnect delays: 1, 2, 4, 8, 16, 30 s (±20%). With a 10 s outage the first attempt after the restart is expected about 15 s after the server was stopped.
- Message delivery: 5 s ACK timeout, 3 retries; "not delivered" (✗) is expected about 20 s after sending.

| ID | Scenario | Steps | Expected | Observed | Time | Pass? |
|----|----------|-------|----------|----------|------|-------|
| R3 | Wi-Fi loss during chat (simulated) | 1. Three users logged in, exchanging messages. 2. Client B's process suspended with `kill -STOP` at T0 = 21:06:05 (no packets from B, like a lost Wi-Fi link). 3. server.log and client A's output watched. 4. Log time of `Idle timeout for user=g3_b` and time A shows LEAVE noted. | Server drops user B within 45 s of silence (30–45 s after T0); other clients get LEAVE | Server logged `Idle timeout for user=g3_b` at 21:06:39. Clients A and C received `LEAVE g3_b` and an updated user list at 21:06:39.238. | 34 s after T0 | Yes |
| R4 | Server stopped, restarted after 10 s | 1. Three clients logged in. 2. Server stopped at T0 (clients show DISCONNECTED). 3. Server restarted about 9 s later. 4. A message was typed while client A was still disconnected. 5. Reconnection and delivery were read from the client timestamps. | Clients reconnect within 60 s (about 15 s after T0), pending message delivered | Clients A, B, C reconnected automatically. The message typed while A was disconnected was sent after the reconnection, ACK received, and shown at B and C. No loss or duplicate. Earlier run (outage about 17 s): A and C reconnected in 16.8 s, B in 30.5 s. | 17.4 s after the drop (about 8.7 s after the server was back); 16.8–30.5 s in the earlier run | Yes |
| R5 | Client killed; server restarted | 1. Three clients logged in, messages a1, b1, c1 sent. 2. Client C killed with `kill -9`. 3. A and B kept chatting (a2, b2 acknowledged). 4. Server stopped and restarted (about 11 s). 5. C logged in again; history and chat.db checked. | Others unaffected; history still visible | A and B received LEAVE g3_c and kept chatting. After the restart both reconnected automatically. The re-login of C showed 12 messages in the history, and all were in chat.db. Repeated twice (8 and 12 messages). | Reconnection 15.8 s after the drop | Yes |
| R6 | Message sent while server is down | 1. Client logged in. 2. Server stopped. 3. A message was sent. 4. The time to the NOT_DELIVERED event was read from the timestamps. | "Not delivered" (✗) shown after retries (about 20 s) | Message shown as pending, then NOT_DELIVERED after the retries. Repeated twice with the same result. | 20.5 s and 20.4 s | Yes |

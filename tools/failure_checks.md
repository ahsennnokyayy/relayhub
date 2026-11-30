# Failure Scenario Checks (R3–R6)

Owner: Group 3 (Ece Sude Öztürk & Rana Kaplan) — GOREVLER.md task 3D.
Fill in on the LAN test day. Times come from server.log and a stopwatch.

| ID | Scenario | Steps | Expected | Observed | Time | Pass? |
|----|----------|-------|----------|----------|------|-------|
| R3 | Laptop Wi-Fi turned off during chat | | Server drops user within 45 s, others get LEAVE | | | |
| R4 | Server stopped, restarted after 10 s | | Clients reconnect within 60 s, pending messages delivered | | | |
| R5 | Client killed in Task Manager; server restarted | | Others unaffected; history still visible | | | |
| R6 | Message sent while server is down | | "Not delivered" (✗) shown after retries | | | |
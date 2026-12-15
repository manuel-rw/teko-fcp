# FCP — File Copy Protocol

A proprietary **UDP-based P2P protocol** written in pure Python (stdlib only) that
copies files from **Client** to **Server**. Files are split into small chunks that
are sent with high throughput, every chunk is protected by a CRC32 checksum, chunks
are validated for **order** (sequence numbers) and **integrity**, and the reassembled
file is verified with a **SHA-256** digest on both the sender and the receiver.

Both hosts run the **same TUI client** (`python fcp.py`); Server additionally runs the
server role inside that TUI and approves incoming transfers in a dialog window.
Works on **Windows and Linux**. Received files land in `~/Downloads` by default.

## Quick start

```bash
git clone <this repo url>
cd teko-fcp
python fcp.py --add-user demo:demo123     # create a user account (once)
```

On **Server** (receiver):

```bash
python fcp.py
# menu: 1) start server  ->  port, shared directory
# every incoming transfer shows an approval dialog [y/N]
```

On **Client** (sender):

```bash
python fcp.py
# menu: 2) connect to a host and authenticate (host:port, username, password)
#       3) list files on the connected host
#       4) send a file (enter the file location)
```

`python fcp.py` alone starts the TUI. Useful flags: `--port`, `--host`,
`--shared-dir`, `--users`, `--download-dir`, `--add-user NAME:PASSWORD`.

## GTK desktop client (Linux, GNOME/Adwaita)

The native GTK 4 + libadwaita app in [`clients/gtk`](clients/gtk/README.md) is
the desktop client — real GNOME styling, no custom theme. The server auto-starts
and is managed from a dialog opened via the `Server: ON :port` button in the
bottom bar (with a connected-users count and dialog next to it); incoming
transfers are approved with an `Adw.AlertDialog`. Remote servers open as
closable tabs via the `+` button in the tab strip (GNOME Terminal style):

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
cd clients/gtk
python3 fcp_gtk.py
```

## Android client (Kivy + KivyMD, Material 3 Expressive)

The Python-based Android app in [`clients/android`](clients/android/README.md)
uses **Kivy + KivyMD 2.0** (Material 3 with wallpaper dynamic colors) and can
be packaged into an APK with buildozer. Same roles as the GTK client: the
server auto-starts and is managed from the bottom navigation bar (incoming
transfers are approved in a Material dialog), remote servers open as tabs via
the `+` button (connect, list, send with progress):

```bash
pip install kivy kivymd
cd clients/android
python3 fcp_android.py          # desktop dev run
./build_apk.sh                  # build + deploy the APK (buildozer)
```

## How it works

### Packet format

```
+--------+----------+------------+-----+-------+-------------+----------+=========+
| magic  | msg_type | session_id | seq | total | payload_len | checksum | payload |
| "FCP1" | 1 byte   | 4 bytes    | 4 B | 4 B   | 4 B         | 4 B      | n B     |
+--------+----------+------------+-----+-------+-------------+----------+=========+
```

All integers are big-endian. `checksum` is a **CRC32** over the whole header (minus the
checksum field) plus the payload — corrupted datagrams are detected and dropped.
Chunks use `seq`/`total` for ordering; control messages use `session_id`.

### Message flow

```mermaid
sequenceDiagram
    autonumber
    participant A as Client (sender)
    participant B as Server (receiver)
    A->>B: CHALLENGE_REQ (username)
    B->>A: CHALLENGE (one-time nonce, salt)
    A->>B: AUTH (username, nonce, HMAC(login key, nonce))
    B->>A: AUTH_OK (session_id)
    A->>B: LIST_REQ
    B->>A: LIST_RESP (JSON file list)
    A->>B: FILE_OFFER {id, name, size, sha256, chunks}
    Note over B: approval dialog [y/N]
    B->>A: FILE_ACCEPT / FILE_REJECT
    loop sliding window (16 chunks)
        A->>B: CHUNK seq=n (CRC32)
        B->>A: CHUNK_ACK seq=n
    end
    A->>B: TRANSFER_DONE
    Note over B: reassemble in order + SHA-256 verify
    B->>A: DONE_ACK (file stored in ~/Downloads)
```

**Login** is challenge-response, so the password never travels. `users.json` keeps a
random salt and the login key `sha256(salt + sha256(password))` per user; the client
derives that key from the password and the salt in the challenge and answers with
`HMAC(login key, nonce)`. Each nonce is valid once for 30 s, so a recorded login can't
be replayed later. Sessions expire after 30 minutes without activity. The login key
alone is enough to log in, so keep `users.json` private (it is git-ignored). The
session id still travels in clear text: someone who can read the traffic can use it
until it expires.

### Transfer pipeline

```mermaid
flowchart LR
    F[file on Client] --> C[chunk into 1400 B chunks]
    C --> S[sliding-window UDP sender]
    S -->|CHUNK seq, CRC32| N((network))
    N --> R[receiver: drop corrupt, buffer out-of-order]
    R -->|CHUNK_ACK| S
    R --> W[write chunks in seq order]
    W --> V[SHA-256 of reassembled file]
    V -->|match| D[~/Downloads on Server]
    V -->|mismatch| X[discard + ERROR]
```

Retransmission: unacknowledged chunks are resent after a timeout (default 0.5 s,
max 10 retries), so packet loss does not stall the transfer.

## Repository layout

| path | purpose |
|---|---|
| `fcp.py` | CLI entry point (`python fcp.py`) |
| `fcp/tui.py` | the single TUI used by both roles |
| `fcp/server.py` | reusable Server server **library** (no UI; inject an `approve` callback) |
| `fcp/client.py` | reusable Client client library |
| `fcp/transfer.py` | chunked UDP transfer engine (window, ACKs, retransmission, reassembly) |
| `fcp/protocol.py` | wire format, packet codec, checksums, chunking |
| `fcp/users.py` | salted password user store |
| `tests/` | unit + loopback end-to-end tests |

## Library usage (without the CLI)

```python
from pathlib import Path
from fcp.server import FCPServer
from fcp.client import FCPClient
from fcp.users import UserStore

users = UserStore("users.json"); users.add_user("demo", "demo123")
server = FCPServer("0.0.0.0", 5000, shared_dir="shared", users=users,
                   download_dir=Path.home() / "Downloads",
                   approve=lambda offer, user: True)   # your own dialog here
server.start()

client = FCPClient("127.0.0.1", 5000)
client.authenticate("demo", "demo123")
print(client.list_files())
client.send_file("report.pdf")
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Covers the packet codec (roundtrip, corruption detection), chunking, hashing,
out-of-order reassembly, SHA-256 mismatch rejection, and full loopback transfers
(server library + client library over real UDP sockets), plus auth success/failure
and approved/rejected offers, transfers over a lossy link, lost control replies,
login replay and session expiry. The GTK client has its own headless smoke test,
see [`clients/gtk`](clients/gtk/README.md).

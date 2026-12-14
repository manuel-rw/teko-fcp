# FCP — File Copy Protocol

A proprietary **UDP-based P2P protocol** written in pure Python (stdlib only) that
copies files from **Host A** to **Host B**. Files are split into small chunks that
are sent with high throughput, every chunk is protected by a CRC32 checksum, chunks
are validated for **order** (sequence numbers) and **integrity**, and the reassembled
file is verified with a **SHA-256** digest on both the sender and the receiver.

Both hosts run the **same TUI client** (`python fcp.py`); Host B additionally runs the
server role inside that TUI and approves incoming transfers in a dialog window.
Works on **Windows and Linux**. Received files land in `~/Downloads` by default.

## Quick start

```bash
git clone <this repo url>
cd teko-fcp
python fcp.py --add-user demo:demo123     # create a user account (once)
```

On **Host B** (receiver):

```bash
python fcp.py
# menu: 1) start server  ->  port, shared directory
# every incoming transfer shows an approval dialog [y/N]
```

On **Host A** (sender):

```bash
python fcp.py
# menu: 2) connect to a host and authenticate (host:port, username, password)
#       3) list files on the connected host
#       4) send a file (enter the file location)
```

`python fcp.py` alone starts the TUI. Useful flags: `--port`, `--host`,
`--shared-dir`, `--users`, `--download-dir`, `--add-user NAME:PASSWORD`.

## GTK desktop client (Linux, GNOME/Adwaita)

A native **GTK 4 + libadwaita** app lives in [`clients/gtk`](clients/gtk/README.md)
— real GNOME styling, no custom theme. The server (Host B) auto-starts and is
managed from a dialog opened via the `Server: ON :port` button in the bottom
bar; incoming transfers are approved with an `Adw.AlertDialog`. Remote servers
open as closable tabs (`Adw.TabView`) via the `+` tab:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
cd clients/gtk
python3 fcp_gtk.py
```

## Qt6 desktop client (Linux)

A PySide6 desktop app lives in [`clients/qt6`](clients/qt6/README.md) — one app
with a **Server (Host B)** tab (approval dialog for incoming transfers) and a
**Client (Host A)** tab (authenticate, list, send with progress bar). It reuses
the same `fcp` core library:

```bash
cd clients/qt6
pip install -r requirements.txt
python main.py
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
    participant A as Host A (sender)
    participant B as Host B (receiver)
    A->>B: AUTH (username, sha256(password))
    B->>A: AUTH_OK (session_id)
    A->>B: LIST_REQ
    B->>A: LIST_RESP (JSON file list)
    A->>B: FILE_OFFER {name, size, sha256, chunks}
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

### Transfer pipeline

```mermaid
flowchart LR
    F[file on Host A] --> C[chunk into 1400 B chunks]
    C --> S[sliding-window UDP sender]
    S -->|CHUNK seq, CRC32| N((network))
    N --> R[receiver: drop corrupt, buffer out-of-order]
    R -->|CHUNK_ACK| S
    R --> W[write chunks in seq order]
    W --> V[SHA-256 of reassembled file]
    V -->|match| D[~/Downloads on Host B]
    V -->|mismatch| X[discard + ERROR]
```

Retransmission: unacknowledged chunks are resent after a timeout (default 0.5 s,
max 10 retries), so packet loss does not stall the transfer.

## Repository layout

| path | purpose |
|---|---|
| `fcp.py` | CLI entry point (`python fcp.py`) |
| `fcp/tui.py` | the single TUI used by both hosts |
| `fcp/server.py` | reusable Host B server **library** (no UI; inject an `approve` callback) |
| `fcp/client.py` | reusable Host A client library |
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
and approved/rejected offers.

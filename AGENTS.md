# AGENTS.md — working with the teko-fcp repository

FCP (File Copy Protocol): a proprietary UDP-based P2P file transfer protocol in
pure Python (stdlib only). One TUI (`python fcp.py`) serves both roles; the Server
server is a reusable library in `fcp/server.py`, the CLI in `fcp/tui.py` is the
only UI implementation.

## Rules for agents

- **Stdlib only for the core.** `fcp/` and `fcp.py` use no third-party packages and
  must run on Windows and Linux. The GTK desktop client in `clients/gtk/` uses
  system packages (python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1), no pip dependency.
  The Android client in `clients/android/` uses pip packages (kivy, kivymd) and
  keeps its UI-free, headless-testable core in `app_core.py` (no kivy imports).
- **Library vs. CLI:** never put UI code (`input`/`print` dialogs) into
  `fcp/server.py`, `fcp/client.py`, `fcp/transfer.py`, `fcp/protocol.py`,
  `fcp/users.py`. UI lives only in `fcp/tui.py` / `fcp.py`. The server gets its
  approval decision through the injectable `approve` callback.
- **Protocol changes** go in `fcp/protocol.py` (packet layout, message types,
  checksums). Keep the packet format documented in README.md in sync.
- **Commits:** semantic commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`),
  one commit per logical chunk of work, and **push after every commit/chunk**.
- **Tests:** add/extend tests in `tests/` for every change; run
  `python -m unittest discover -s tests` before committing. Loopback tests use
  real UDP sockets on 127.0.0.1.
- **Cross-platform:** use `pathlib`, never hardcoded `/`; clear screen via
  `os.name == "nt"`; passwords via `getpass` only when stdin is a tty.
- Received files go to `~/Downloads` by default (override with `--download-dir`).

## Architecture map

```
fcp.py            entry point: python fcp.py [--port ...] [--add-user u:p]
fcp/tui.py        single TUI: menu, approval dialog, background stdin reader
fcp/server.py     FCPServer library: auth sessions, LIST, FILE_OFFER -> approve
                  callback -> recv chunks -> ~/Downloads, events via queue.Queue
fcp/client.py     FCPClient library: authenticate / list_files / offer_file / send_file
fcp/transfer.py   sliding-window UDP sender + ChunkAssembler (order + SHA-256)
fcp/protocol.py   packet codec (magic FCP1, CRC32), chunking, hashing
fcp/users.py      UserStore: salted sha256(password) hashes in users.json
tests/            unittest suite incl. loopback end-to-end tests
clients/gtk/       GTK4 + libadwaita desktop app (Linux/GNOME): Server dialog + closable client tabs, reuses fcp/
clients/android/   Kivy + KivyMD 2.0 (Material 3 Expressive) Android app: app_core.py (UI-free, headless-tested) + fcp_android.py UI; buildozer.spec for the APK
```

## Common tasks

- Add a message type: extend `MessageType` + dispatch in `FCPServer._dispatch`,
  update README packet docs and Mermaid diagrams.
- Change chunk size: `fcp/protocol.py` `CHUNK_SIZE` (keep under MTU minus header).
- Run a manual two-process test: start `python fcp.py` twice (server on Server with
  option 1, client on Client with options 2–4), or use the loopback tests.

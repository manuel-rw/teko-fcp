# FCP Qt6 desktop client (Linux)

A Python/PySide6 desktop app for the FCP protocol. One app serves both roles:

- **Server (Host B) tab** — start the server, approve incoming transfers in a
  dialog window; received files go to `~/Downloads` (configurable).
- **Client (Host A) tab** — connect + authenticate, list the remote host's
  files, send a file with a progress bar.

The app reuses the core library from the repository root (`../../fcp`), so the
protocol, checksums and transfer engine are identical to the terminal client.

## Setup and run

```bash
cd clients/qt6
pip install -r requirements.txt        # PySide6
python main.py                        # on a Linux desktop with a display
```

On a headless machine the app can be smoke-tested offscreen:

```bash
QT_QPA_PLATFORM=offscreen python test_app.py
```

## Notes

- The core `fcp` package stays stdlib-only; PySide6 is only required for this
  GUI client (`requirements.txt`).
- Add accounts in the Server tab ("Add user...") or via the terminal CLI:
  `python fcp.py --add-user demo:demo123`.

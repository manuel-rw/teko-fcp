# FCP Qt6 desktop client (Linux)

A Python/PySide6 desktop app for the FCP protocol, styled in **Adwaita /
GNOME 50** look: Fusion style + a QSS built from the official libadwaita CSS
variables ([css-variables](https://gnome.pages.gitlab.gnome.org/libadwaita/doc/main/css-variables.html)),
with light and dark variants picked from the system color scheme.
One app serves both roles:

- The **server auto-starts** on launch. Its state is shown as a clickable
  **`Server: ON :5000` / `OFF` button in the bottom right** of the status
  bar — clicking it opens the **server dialog** (Host B: settings, start/stop,
  add user, log). Incoming transfers pop an approval dialog; received files
  go to `~/Downloads` (configurable).
- **Multiple servers as tabs at the top**: the permanent `+` tab opens a new
  connection tab per remote server (`user@host:port`) — authenticate, list the
  remote host's files, send a file with a progress bar. Tabs are **closable**
  (✕) and disconnect gracefully; a per-tab **Disconnect** button does the
  same without closing the tab. Dark mode is detected from Qt's color scheme,
  falling back to GNOME's `gsettings color-scheme`.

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

# FCP GTK client (Linux, GNOME / Adwaita)

Native **GTK 4 + libadwaita** desktop client for the FCP protocol — real GNOME
styling, no custom theme needed. One app, both roles:

- The **server (Server) auto-starts**; click the **`Server: ON :5000` button in
  the bottom bar** to open the server dialog (settings, start/stop, add user,
  log). Incoming transfers pop an **Adw.AlertDialog** for approval; received
  files go to `~/Downloads`.
- **Remote servers open as closable tabs** (Adw.TabView) via the `+` button:
  connect + authenticate, list the remote files, send a file with a progress
  bar, or disconnect.

It reuses the core `fcp` library from the repository root, so the protocol,
checksums and transfer engine are identical to the TUI and the Qt client.

## Setup and run (Debian/Ubuntu, GNOME 46+)

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
cd clients/gtk
python3 fcp_gtk.py
```

(Fedora: `sudo dnf install python3-gobject gtk4 libadwaita`;
Arch: `sudo pacman -S python-gobject gtk4 libadwaita`.)

## Headless smoke test

```bash
sudo apt install xvfb
Xvfb :99 & DISPLAY=:99 python3 test_app.py
```

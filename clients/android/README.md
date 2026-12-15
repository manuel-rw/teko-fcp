# FCP Android client (Kivy + KivyMD 2.0, Material 3 Expressive)

Python-based Android port of the [GTK desktop client](../gtk/README.md), built
on **Kivy + KivyMD 2.0** — the Python framework pair that implements **Material
3** (the design system behind Material 3 Expressive) and can be packaged into
a real APK with buildozer. It reuses the core `fcp` library from the repository
root, so the protocol, checksums and transfer engine are identical to the TUI
and the GTK client.

One app, both roles, like the GTK client:

- The **server (receiver) auto-starts**; manage it from the **Server**
  destination of the bottom navigation bar (port, shared dir, downloads dir,
  users file, start/stop, add user, connected users, log). Incoming transfers
  pop an **MDDialog** with Approve/Reject; received files go to the app's
  `Downloads` dir.
- **Remote servers (sender) open as tabs** via the `+` button in the top app
  bar (close the current tab with the `x` button): connect + authenticate,
  list remote files, send a file (path field) with a progress bar, disconnect.

## Material 3 Expressive mapping

KivyMD 2.0 is the Python implementation of Material 3, which is what Material
3 Expressive extends:

- **Dynamic color** — `theme_cls.dynamic_color = True` builds the whole color
  scheme from the Android wallpaper (Material You), refreshed on resume.
- **Expressive shape** — fully rounded components (buttons `radius=20dp`,
  dialogs `radius=28dp`, pill navigation indicator).
- **Expressive motion** — springy tab indicator (`indicator_transition=
  "out_expo"`), button press scale/ripple behaviors, dialog/snackbar motion.
- **Type scale** — MD3 roles (`Headline`, `Title`, `Body`) for headings.

## Run on a desktop (development)

```bash
pip install kivy kivymd
cd clients/android
python3 fcp_android.py
```

## Build the APK (Android)

```bash
pip install buildozer          # plus a JDK and Android SDK
cd clients/android
./build_apk.sh                 # copies ../../fcp in, then: buildozer android debug deploy run
```

`build_apk.sh` copies the core `fcp` package next to the app so the APK is
self-contained; `buildozer.spec` requests the `INTERNET` permission (FCP is
UDP). On Android the server's shared dir, downloads dir and `users.json`
default to the app-private data dir.

## Tests

```bash
cd clients/android
python3 test_core.py                       # headless: bridge + loopback transfer, no display needed
xvfb-run -a python3 test_app.py            # GUI smoke test (needs kivy/kivymd + a display)
```

`test_core.py` verifies the UI-free core (`app_core.py`): the approval bridge
blocks the server thread until answered, the server controller auto-starts,
and a full loopback transfer (authenticate, list, send, sha256-verified) works.
`test_app.py` drives the real KivyMD app: auto-start, status label, tab
add/close, auth, list and a verified transfer.

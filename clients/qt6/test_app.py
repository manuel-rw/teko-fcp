#!/usr/bin/env python3
"""Offscreen smoke test for the Qt6 app: server tab + client library.

Run:  QT_QPA_PLATFORM=offscreen python test_app.py
Exits 0 when a file sent via FCPClient arrives verified in the download dir.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root: fcp
sys.path.insert(0, str(Path(__file__).resolve().parent))       # this dir

from PySide6.QtWidgets import QApplication, QMessageBox

from fcp.client import FCPClient
from fcp.users import UserStore
from main_window import MainWindow


def main() -> int:
    tmp = tempfile.mkdtemp()
    os.chdir(tmp)  # keep users.json / shared dir out of the repo
    shared = Path(tmp) / "shared"
    downloads = Path(tmp) / "Downloads"
    shared.mkdir()
    downloads.mkdir()
    (shared / "hello.txt").write_bytes(b"hi from shared")
    users_file = Path(tmp) / "users.json"
    UserStore(users_file).add_user("demo", "demo123")

    # auto-approve every dialog
    QMessageBox.question = staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes)

    app = QApplication([])
    win = MainWindow()
    app.processEvents()  # let the auto-start (QTimer.singleShot) run
    sd = win.server_dialog
    assert sd.server and sd.server.running, "auto-start failed"
    assert win.server_status_btn.text().startswith("Server: ON"), win.server_status_btn.text()

    # top tabs hold server connections only, plus the "+" tab; tabs closable
    assert win.tabs.count() == 1 and win.tabs.tabText(0) == "+"
    assert win.tabs.tabsClosable()
    win.add_connection()
    assert win.tabs.count() == 2 and win.tabs.tabText(0) == "new server"

    # closing a connection tab disconnects gracefully and removes the tab
    conn_tab = win.tabs.widget(0)
    win._close_tab(0)
    assert win.tabs.count() == 1 and conn_tab.client is None

    # dark-mode detection returns a real verdict
    from theme import detect_dark
    assert isinstance(detect_dark(app), bool)

    # reconfigure the auto-started server onto a free port with our fixtures
    st = win.server_dialog
    st.stop_server()
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    st.port.setValue(port)
    st.shared_dir.setText(str(shared))
    st.download_dir.setText(str(downloads))
    st.users_file.setText(str(users_file))
    st.start_server()
    assert st.server and st.server.running, "server did not start"
    assert win.server_status_btn.text() == f"Server: ON :{port}", win.server_status_btn.text()

    client = FCPClient("127.0.0.1", port, timeout=2.0)
    assert client.authenticate("demo", "demo123") == "demo"
    files = client.list_files()
    assert files == [{"name": "hello.txt", "size": 14}], files

    payload = os.urandom(5000)
    src = Path(tmp) / "payload.bin"
    src.write_bytes(payload)

    # send in a worker thread (like ClientTab does) so the GUI thread can
    # service the approval dialog while the transfer waits for FILE_ACCEPT
    import threading
    outcome = {}
    t = threading.Thread(target=lambda: outcome.setdefault(
        "r", client.send_file(src)), daemon=True)
    t.start()
    while t.is_alive():
        app.processEvents()
        time.sleep(0.02)
    info = outcome["r"]
    assert info["chunks"] == 4, info

    received = downloads / "payload.bin"
    deadline = time.time() + 10
    while not received.exists() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.05)
    assert received.exists(), "file was not stored in the download dir"
    assert received.read_bytes() == payload, "integrity mismatch"

    deadline = time.time() + 5
    log = st.log.toPlainText()
    while "sha256 verified" not in log and time.time() < deadline:
        app.processEvents()
        time.sleep(0.05)
        log = st.log.toPlainText()
    assert "approved" in log and "sha256 verified" in log, log

    client.close()
    st.stop_server()

    # render the window offscreen to verify the background renders opaque
    win.show()
    for _ in range(10):
        app.processEvents()
        time.sleep(0.05)
    img = win.grab()
    assert not img.isNull() and img.width() == 780, "window did not render"
    shot = Path(tmp) / "gui.png"
    img.save(str(shot))
    assert shot.stat().st_size > 1000, "rendered window looks empty"
    print("screenshot:", shot)

    print("QT SMOKE TEST OK: approved transfer stored and sha256 verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())

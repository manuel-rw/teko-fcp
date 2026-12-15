#!/usr/bin/env python3
"""GUI smoke test for the KivyMD Android client (needs a display):

    pip install kivy kivymd
    xvfb-run -a python3 test_app.py

Verifies: app builds, server auto-starts, the status label updates, a
connection tab can be added/closed, and a client can authenticate, list and
send a file which lands sha256-verified in the download dir (approvals are
auto-accepted by replacing the bridge callback, like the GTK smoke test).
"""

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from kivy.clock import Clock

from fcp.client import FCPClient
from fcp.users import UserStore


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    shared = tmp / "shared"
    downloads = tmp / "Downloads"
    shared.mkdir()
    downloads.mkdir()
    (shared / "hello.txt").write_bytes(b"hi from android")
    users_file = tmp / "users.json"
    UserStore(users_file).add_user("demo", "demo123")
    (tmp / "payload.bin").write_bytes(os.urandom(20000))

    os.environ["FCP_PORT"] = "5066"
    import fcp_android

    app = fcp_android.FcpApp()
    app.default_shared = shared
    app.default_downloads = downloads
    app.default_users_file = users_file
    state = {}

    def step_setup(*_):
        # auto-accept every approval dialog (as the GTK smoke test does)
        app.bridge.callback = lambda offer, user: True
        app.stop_server()
        app.start_server(5066, str(shared), str(downloads), str(users_file))
        assert app.controller.running, "server did not start"
        assert app.controller.status_text() == "ON :5066"
        assert "Server: ON :5066" in app.server_panel.users_label.text
        # one "new client" tab exists; adding and closing tabs works
        assert len(app.connection_tabs) == 1
        tab2 = app.add_connection_tab()
        assert len(app.connection_tabs) == 2
        assert app.tabs.get_current_tab() is tab2.tab_item
        app.remove_connection_tab(tab2)
        assert len(app.connection_tabs) == 1
        # progress hidden while not connected
        tab = app.connection_tabs[0]
        assert tab.progress.opacity == 0 and tab.progress.disabled
        assert tab.connect_btn.disabled is False
        state["ok"] = True
        return False

    def step_transfer(*_):
        client = FCPClient("127.0.0.1", 5066, timeout=2.0)
        assert client.authenticate("demo", "demo123") == "demo"
        assert client.list_files() == [{"name": "hello.txt", "size": 14}]
        info = client.send_file(tmp / "payload.bin")
        assert info["chunks"] == 15, info
        client.close()
        received = downloads / "payload.bin"
        assert received.exists() and received.read_bytes() == (tmp / "payload.bin").read_bytes()
        state["transfer_ok"] = True
        app.stop()
        return False

    def on_start():
        Clock.schedule_once(step_setup, 0.5)
        Clock.schedule_once(step_transfer, 1.5)

    app.bind(on_start=lambda *_: on_start())
    app.run()

    assert state.get("ok") and state.get("transfer_ok"), state
    print("ANDROID GUI SMOKE TEST OK: auto-start, status, tabs, auth, list, transfer verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())

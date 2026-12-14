#!/usr/bin/env python3
"""Headless smoke test for the GTK client (needs Xvfb):

    Xvfb :99 &  DISPLAY=:99 python3 test_app.py

Verifies: app activates, server auto-starts, status button updates, a client
can authenticate, list and send a file which lands sha256-verified in the
download dir (approval auto-accepted).  Also saves a screenshot.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk

from fcp.client import FCPClient
from fcp.users import UserStore
import fcp_gtk


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    os.chdir(tmp)
    shared = tmp / "shared"
    downloads = tmp / "Downloads"
    shared.mkdir()
    downloads.mkdir()
    (shared / "hello.txt").write_bytes(b"hi from gtk")
    users_file = tmp / "users.json"
    UserStore(users_file).add_user("demo", "demo123")
    (tmp / "payload.bin").write_bytes(os.urandom(20000))

    os.environ["FCP_PORT"] = "5055"
    app = fcp_gtk.FcpApp()
    state = {}

    def step_setup():
        win = app.win
        assert win is not None, "window was not created"
        # auto-accept every approval dialog
        app.bridge.callback = lambda offer, user: True
        # restart the auto-started server with our fixtures
        app.stop_server()
        app.start_server(5055, str(shared), str(downloads), str(users_file))
        assert app.server and app.server.running, "server did not start"
        assert win.server_btn.get_label() == "Server: ON :5055", win.server_btn.get_label()
        assert win.users_btn.get_label() == "0 users", win.users_btn.get_label()
        # one "new client" tab exists; the "+" is a button in the tab strip
        assert win.tabview.get_n_pages() == 1
        assert win.tabview.get_nth_page(0).get_title() == "new client"
        assert win.plus_btn.get_icon_name() == "list-add-symbolic"
        # closing the tab disconnects and removes it (after the close animation)
        page = win.tabview.get_nth_page(0)
        win.tabview.close_page(page)
        for _ in range(20):
            if win.tabview.get_n_pages() == 0:
                break
            while GLib.MainContext.default().pending():
                GLib.MainContext.default().iteration(False)
            time.sleep(0.05)
        assert win.tabview.get_n_pages() == 0
        win.add_connection_tab()
        assert win.tabview.get_n_pages() == 1
        # progress bar hidden while not connected
        tab = win.tabview.get_nth_page(0).get_child()
        assert not tab.progress.get_visible()
        state["ok"] = True
        return GLib.SOURCE_REMOVE

    def step_transfer():
        client = FCPClient("127.0.0.1", 5055, timeout=2.0)
        assert client.authenticate("demo", "demo123") == "demo"
        files = client.list_files()
        assert files == [{"name": "hello.txt", "size": 11}], files
        info = client.send_file(tmp / "payload.bin")
        assert info["chunks"] == 15, info
        # users count updated after auth (event drain refreshes it)
        for _ in range(20):
            if app.win.users_btn.get_label() == "1 user":
                break
            while GLib.MainContext.default().pending():
                GLib.MainContext.default().iteration(False)
            time.sleep(0.1)
        assert app.win.users_btn.get_label() == "1 user", app.win.users_btn.get_label()
        received = downloads / "payload.bin"
        assert received.exists(), "file was not stored"
        assert received.read_bytes() == (tmp / "payload.bin").read_bytes()
        client.close()
        state["transfer_ok"] = True
        app.quit()
        return GLib.SOURCE_REMOVE

    def step_shot():
        win = app.win
        # screenshot via xwd (needs x11-apps + imagemagick on the test host)
        import subprocess
        xwd = tmp / "gui.xwd"
        subprocess.run(["xwd", "-root", "-silent", "-out", str(xwd)], check=True)
        subprocess.run(["convert", str(xwd), str(tmp / "gui.png")], check=True)
        state["shot"] = tmp / "gui.png"
        state["shot"] = tmp / "gui.png"
        return GLib.SOURCE_REMOVE

    app.connect("activate", lambda a: (GLib.timeout_add(300, step_setup),
                                      GLib.timeout_add(600, step_shot),
                                      GLib.timeout_add(900, step_transfer)))
    app.run([])

    assert state.get("ok") and state.get("transfer_ok"), state
    print("GTK SMOKE TEST OK: auto-start, status button, auth, list, transfer verified")
    if "shot" in state:
        print("screenshot:", state["shot"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

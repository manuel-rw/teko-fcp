#!/usr/bin/env python3
"""FCP GTK4 + libadwaita desktop client (Linux, GNOME/Adwaita style).

Run on a GNOME Linux desktop:
    sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
    python3 fcp_gtk.py

One app, both roles: the server (Server) auto-starts and is managed from a
dialog opened via the "Server: ON/OFF" button in the bottom bar; incoming
transfers are approved with an Adw.AlertDialog.  Remote servers (Client)
open as closable tabs (Adw.TabView) via the "+" tab.

Reuses the core library from the repository root (../../fcp).
"""

import os
import queue
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root: fcp package

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from fcp.client import ClientError, FCPClient
from fcp.server import FCPServer
from fcp.users import UserStore

DEFAULT_PORT = int(os.environ.get("FCP_PORT", "5000"))
APP_ID = "io.github.manuelrw.teko-fcp"


class ApprovalBridge:
    """Server library callback -> Adw.AlertDialog on the GTK main thread."""

    def __init__(self, window: Adw.ApplicationWindow):
        self.window = window
        self.pending: "queue.Queue[tuple[dict, str, threading.Event, dict]]" = queue.Queue()
        GLib.timeout_add(100, self._poll)

    def callback(self, offer: dict, user: str) -> bool:
        done = threading.Event()
        answer: dict = {}
        self.pending.put((offer, user, done, answer))
        done.wait()
        return bool(answer.get("accept"))

    def _poll(self) -> bool:
        while True:
            try:
                offer, user, done, answer = self.pending.get_nowait()
            except queue.Empty:
                return GLib.SOURCE_CONTINUE
            dlg = Adw.AlertDialog(
                heading=f"Incoming transfer from {user}",
                body=f"{offer['name']} ({offer['size']} bytes, {offer['chunks']} chunks)",
            )
            dlg.add_response("reject", "Reject")
            dlg.add_response("approve", "Approve")
            dlg.set_response_appearance("approve", Adw.ResponseAppearance.SUGGESTED)
            dlg.set_default_response("approve")
            dlg.set_close_response("reject")

            def on_response(d, response, ev=done, ans=answer):
                ans["accept"] = response == "approve"
                ev.set()

            dlg.connect("response", on_response)
            dlg.present(self.window)


class ServerDialog:
    """Server server management dialog (opened from the status button).

    Wraps an Adw.Dialog (Adw.Dialog is not subclassable via PyGObject here).
    """

    def __init__(self, app: "FcpApp"):
        self.app = app
        self.dialog = Adw.Dialog()
        self.dialog.set_content_width(520)
        self.dialog.set_content_height(440)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12,
                      margin_bottom=12, margin_start=12, margin_end=12)
        box.append(Gtk.Label(label="FCP Server (Server)", css_classes=["title-2"],
                             halign=Gtk.Align.START))
        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        self.port = Gtk.SpinButton.new_with_range(1024, 65535, 1)
        self.port.set_value(app.port)
        self.shared = Gtk.Entry(text="shared")
        self.downloads = Gtk.Entry(text=str(Path.home() / "Downloads"))
        self.users = Gtk.Entry(text="users.json")
        for row, (label, w) in enumerate(
                [("Port", self.port), ("Shared dir", self.shared),
                 ("Downloads", self.downloads), ("Users file", self.users)]):
            grid.attach(Gtk.Label(label=label, halign=Gtk.Align.END), 0, row, 1, 1)
            grid.attach(w, 1, row, 1, 1)
        box.append(grid)

        btns = Gtk.Box(spacing=8)
        self.start_btn = Gtk.Button(label="Start server")
        self.start_btn.connect("clicked", self.on_start)
        self.stop_btn = Gtk.Button(label="Stop server")
        self.stop_btn.connect("clicked", self.on_stop)
        self.stop_btn.set_sensitive(False)
        add_user = Gtk.Button(label="Add user...")
        add_user.connect("clicked", self.on_add_user)
        btns.append(self.start_btn)
        btns.append(self.stop_btn)
        btns.append(add_user)
        box.append(btns)

        self.log = Gtk.TextView(editable=False, monospace=True)
        scrolled = Gtk.ScrolledWindow(child=self.log, vexpand=True, hexpand=True)
        box.append(scrolled)
        self.dialog.set_child(box)

    def present(self, parent) -> None:
        self.dialog.present(parent)

    def append_log(self, msg: str) -> None:
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), msg + "\n")

    def on_start(self, *_):
        self.app.start_server(int(self.port.get_value()), self.shared.get_text(),
                             self.downloads.get_text(), self.users.get_text())

    def on_stop(self, *_):
        self.app.stop_server()

    def on_add_user(self, *_):
        # minimal: reuse the CLI-style account creation via a small inline dialog
        dlg = Adw.AlertDialog(heading="Add user", body="Create a new account.")
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, margin_top=8)
        name = Gtk.Entry(placeholder_text="username")
        pw = Gtk.Entry(placeholder_text="password", visibility=False)
        grid.attach(name, 0, 0, 2, 1)
        grid.attach(pw, 0, 1, 2, 1)
        dlg.set_extra_child(grid)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("add", "Add")
        dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)

        def on_response(d, response):
            if response == "add":
                store = UserStore(self.users.get_text())
                try:
                    store.add_user(name.get_text().strip(), pw.get_text())
                    self.append_log(f"user {name.get_text().strip()!r} added")
                except ValueError as exc:
                    self.append_log(f"error: {exc}")

        dlg.connect("response", on_response)
        dlg.present(self.app.win)

    # keep references used by FcpApp tidy
    @property
    def widget(self):
        return self.dialog


class UsersDialog:
    """Dialog listing the users currently connected to the server."""

    def __init__(self, app: "FcpApp"):
        self.app = app
        self.dialog = Adw.Dialog()
        self.dialog.set_content_width(320)
        self.dialog.set_content_height(300)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                      margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        box.append(Gtk.Label(label="Connected users", css_classes=["title-2"],
                             halign=Gtk.Align.START))
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        box.append(self.listbox)
        self.dialog.set_child(box)
        self._timer = None
        self.dialog.connect("closed", self._on_closed)

    def present(self, parent) -> None:
        self._refresh()
        self._timer = GLib.timeout_add(500, self._refresh)
        self.dialog.present(parent)

    def _on_closed(self, *_):
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None

    def _refresh(self) -> bool:
        server = self.app.server
        users = server.connected_users() if server and server.running else []
        while (row := self.listbox.get_first_child()) is not None:
            self.listbox.remove(row)
        if not users:
            self.listbox.append(Gtk.Label(label="no users connected",
                                         css_classes=["dim-label"],
                                         margin_top=6, margin_bottom=6, margin_start=8))
        for u in users:
            self.listbox.append(Gtk.Label(label=u, halign=Gtk.Align.START,
                                           margin_top=6, margin_bottom=6, margin_start=8))
        return GLib.SOURCE_CONTINUE


class ServerConnectionTab(Gtk.Box):
    """One tab per remote server: connect, list files, send a file."""

    def __init__(self, app: "FcpApp", page: Adw.TabPage):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                         margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        self.app = app
        self.page = page
        self.client: FCPClient | None = None

        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        self.host = Gtk.Entry(text="127.0.0.1")
        self.port = Gtk.Entry(text=str(app.port))
        self.username = Gtk.Entry(text="demo")
        self.password = Gtk.Entry(visibility=False)
        for row, (label, w) in enumerate([("Host", self.host), ("Port", self.port),
                                         ("Username", self.username), ("Password", self.password)]):
            grid.attach(Gtk.Label(label=label, halign=Gtk.Align.END), 0, row, 1, 1)
            grid.attach(w, 1, row, 1, 1)
        self.append(grid)

        btns = Gtk.Box(spacing=8)
        self.connect_btn = Gtk.Button(label="Connect && authenticate")
        self.connect_btn.add_css_class("suggested-action")
        self.connect_btn.connect("clicked", self.on_connect)
        self.list_btn = Gtk.Button(label="List remote files")
        self.list_btn.connect("clicked", self.on_list)
        self.list_btn.set_sensitive(False)
        self.send_btn = Gtk.Button(label="Send file...")
        self.send_btn.connect("clicked", self.on_send)
        self.send_btn.set_sensitive(False)
        self.disconnect_btn = Gtk.Button(label="Disconnect")
        self.disconnect_btn.connect("clicked", self.on_disconnect)
        self.disconnect_btn.set_sensitive(False)
        for b in (self.connect_btn, self.list_btn, self.send_btn, self.disconnect_btn):
            btns.append(b)
        self.append(btns)

        self.files = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.files.add_css_class("boxed-list")
        self.append(self.files)
        self.progress = Gtk.ProgressBar()
        self.progress.set_visible(False)  # only shown while connected
        self.append(self.progress)
        self.status = Gtk.Label(label="not connected", halign=Gtk.Align.START)
        self.append(self.status)

    def toast(self, msg: str) -> None:
        self.app.win.toast(msg)

    def on_connect(self, *_):
        try:
            port = int(self.port.get_text())
        except ValueError:
            self.toast("Port must be a number")
            return
        self.client = FCPClient(self.host.get_text().strip(), port)
        try:
            name = self.client.authenticate(self.username.get_text().strip(), self.password.get_text())
        except (ClientError, OSError) as exc:
            self.toast(f"Connect failed: {exc}")
            self.client.close()
            self.client = None
            return
        title = f"{name}@{self.host.get_text().strip()}:{port}"
        self.page.set_title(title)
        self.status.set_label(f"authenticated as {name!r}")
        self.list_btn.set_sensitive(True)
        self.send_btn.set_sensitive(True)
        self.disconnect_btn.set_sensitive(True)
        self.connect_btn.set_sensitive(False)
        self.progress.set_visible(True)

    def on_list(self, *_):
        if not self.client or not self.client.session_id:
            return
        try:
            files = self.client.list_files()
        except (ClientError, OSError) as exc:
            self.toast(f"List failed: {exc}")
            return
        while (row := self.files.get_first_child()) is not None:
            self.files.remove(row)
        for f in files:
            self.files.append(Gtk.Label(label=f"{f['name']}  ({f['size']} bytes)",
                                       halign=Gtk.Align.START, margin_top=4, margin_bottom=4,
                                       margin_start=8))
        self.status.set_label(f"{len(files)} file(s) on remote host")

    def on_send(self, *_):
        if not self.client or not self.client.session_id:
            return
        dlg = Gtk.FileDialog(title="Choose file to send")
        dlg.open(self.app.win, None, self._on_file_chosen)

    def _on_file_chosen(self, dlg, result):
        try:
            file = dlg.open_finish(result)
        except GLib.Error:
            return  # cancelled
        path = file.get_path()
        self.send_btn.set_sensitive(False)
        self.status.set_label(f"sending {Path(path).name} ...")
        client = self.client

        def work():
            try:
                res = client.send_file(path, progress=lambda d, t: GLib.idle_add(
                    self.progress.set_fraction, d / t if t else 1.0))
                GLib.idle_add(self._on_sent, res, None)
            except Exception as exc:
                GLib.idle_add(self._on_sent, None, exc)

        threading.Thread(target=work, daemon=True).start()

    def _on_sent(self, result, exc):
        self.send_btn.set_sensitive(True)
        if exc is not None:
            self.toast(f"Transfer failed: {exc}")
            self.status.set_label("transfer failed")
        else:
            self.progress.set_fraction(1.0)
            self.status.set_label(
                f"sent {result['name']} ({result['size']} bytes, {result['chunks']} chunks) "
                "- sha256 verified by receiver")
            self.toast(f"Sent {result['name']} - verified by receiver")

    def on_disconnect(self, *_):
        self.disconnect()
        self.page.set_title("new client")

    def disconnect(self) -> None:
        if self.client:
            self.client.close()
            self.client = None
        self.connect_btn.set_sensitive(True)
        self.list_btn.set_sensitive(False)
        self.send_btn.set_sensitive(False)
        self.disconnect_btn.set_sensitive(False)
        self.progress.set_fraction(0.0)
        self.progress.set_visible(False)
        while (row := self.files.get_first_child()) is not None:
            self.files.remove(row)
        self.status.set_label("disconnected")


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: "FcpApp"):
        super().__init__(application=app, title="FCP - File Copy Protocol",
                         default_width=780, default_height=600)
        self.app = app

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="FCP", subtitle="File Copy Protocol"))
        toolbar.add_top_bar(header)

        self.tabview = Adw.TabView()
        self.tabview.connect("close-page", self.on_close_page)
        self.tabbar = Adw.TabBar()
        self.tabbar.set_view(self.tabview)
        # GNOME Terminal style: tab strip with a "+" button at its right end
        tabstrip = Gtk.Box(spacing=0)
        tabstrip.append(self.tabbar)
        self.plus_btn = Gtk.Button(icon_name="list-add-symbolic", valign=Gtk.Align.CENTER)
        self.plus_btn.set_tooltip_text("New client connection")
        self.plus_btn.connect("clicked", lambda *_: self.add_connection_tab())
        tabstrip.append(self.plus_btn)
        toolbar.add_top_bar(tabstrip)

        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(self.tabview)
        toolbar.set_content(self.toast_overlay)

        bottom = Gtk.Box(spacing=8, margin_top=4, margin_bottom=4, margin_start=8, margin_end=8)
        self.users_btn = Gtk.Button(label="0 users")
        self.users_btn.set_tooltip_text("Show connected users")
        self.users_btn.connect("clicked", lambda *_: UsersDialog(self.app).present(self))
        self.server_btn = Gtk.Button(label="Server: OFF")
        self.server_btn.connect("clicked", lambda *_: self.app.server_dialog.present(self))
        bottom.append(self.users_btn)
        bottom.append(self.server_btn)
        toolbar.add_bottom_bar(bottom)

        self.set_content(toolbar)
        self.add_connection_tab()

    def add_connection_tab(self):
        tab = ServerConnectionTab(self.app, None)
        page = self.tabview.append(tab)
        tab.page = page
        page.set_title("new client")
        self.tabview.set_selected_page(page)
        return tab

    def on_close_page(self, view, page) -> bool:
        widget = page.get_child()
        if isinstance(widget, ServerConnectionTab):
            widget.disconnect()
        view.close_page_finish(page, True)  # actually remove the page
        return False

    def toast(self, msg: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=msg))

    def set_server_status(self, running: bool, desc: str) -> None:
        self.server_btn.set_label(f"Server: {desc}")
        if running:
            self.server_btn.add_css_class("success")
            self.server_btn.remove_css_class("destructive-action")
        else:
            self.server_btn.add_css_class("destructive-action")
            self.server_btn.remove_css_class("success")
        self.update_users_count()

    def update_users_count(self) -> None:
        server = self.app.server
        n = len(server.connected_users()) if server and server.running else 0
        self.users_btn.set_label(f"{n} user{'s' if n != 1 else ''}")


class FcpApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.port = DEFAULT_PORT
        self.server: FCPServer | None = None
        self.win: MainWindow | None = None
        self.server_dialog: ServerDialog | None = None
        self.bridge: ApprovalBridge | None = None
        self._log_timer = None

    def do_activate(self):
        if self.win is None:
            self.win = MainWindow(self)
            self.bridge = ApprovalBridge(self.win)
            self.server_dialog = ServerDialog(self)
            GLib.idle_add(self.start_server, self.port, "shared",
                          str(Path.home() / "Downloads"), "users.json", True)
        self.win.present()

    def start_server(self, port: int, shared: str, downloads: str, users_file: str,
                     auto: bool = False) -> bool:
        if self.server and self.server.running:
            return GLib.SOURCE_REMOVE
        users_path = Path(users_file)
        users = UserStore(users_path)
        if not users.usernames():
            if auto and not users_path.exists():
                users.add_user("demo", "demo123")
                self._log(f"created {users_path.resolve()} with demo account 'demo'/'demo123'")
            else:
                self._log(f"WARNING: no users in {users_path.resolve()} yet")
        self.server = FCPServer("0.0.0.0", port, shared_dir=shared, users=users,
                               download_dir=downloads, approve=self.bridge.callback)
        self.server.start()
        self._log(f"server listening on port {self.server.address[1]}")
        self.win.set_server_status(True, f"ON :{self.server.address[1]}")
        self._log_timer = GLib.timeout_add(100, self._drain_events)
        return GLib.SOURCE_REMOVE

    def stop_server(self) -> None:
        if self.server:
            self.server.stop()
            self.server = None
        self._log("server stopped")
        if self.win:
            self.win.set_server_status(False, "OFF")

    def _drain_events(self) -> bool:
        if self.server is None:
            return GLib.SOURCE_REMOVE
        while True:
            try:
                self._log(self.server.events.get_nowait())
            except queue.Empty:
                if self.win:
                    self.win.update_users_count()
                return GLib.SOURCE_CONTINUE

    def _log(self, msg: str) -> None:
        if self.server_dialog:
            GLib.idle_add(self.server_dialog.append_log, msg)

    def do_shutdown(self):
        self.stop_server()
        Adw.Application.do_shutdown(self)


def main() -> int:
    app = FcpApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())

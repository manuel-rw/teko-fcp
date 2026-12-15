#!/usr/bin/env python3
"""FCP Android client (Kivy + KivyMD 2.0, Material 3 Expressive style).

Python-based Android port of the GTK desktop client
(../../gtk/fcp_gtk.py), built on Kivy/KivyMD and reusing the core ``fcp``
library from the repository root, so the protocol, checksums and transfer
engine are identical to the TUI and the GTK client.

Material 3 Expressive mapping (KivyMD 2.0 implements Material 3):
- dynamic color scheme from the wallpaper (``theme_cls.dynamic_color``),
- expressive rounded shapes (MDButton radius 20dp, MDDialog radius 28dp),
- springy motion (MDTabs indicator transition, button scale/ripple behaviors).

One app, both roles, like the GTK client: the local server (receiver)
auto-starts and is managed from the "Server" destination of the bottom
navigation bar; incoming transfers pop an MDDialog for approval.  Remote
servers (sender) open as tabs via the "+" button in the top app bar.

Run on a desktop for development:
    pip install kivy kivymd
    python3 fcp_android.py

Build an APK with buildozer (see buildozer.spec / README.md).
"""

import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root: fcp package

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout

from kivymd.app import MDApp
from kivymd.uix.appbar import (
    MDActionTopAppBarButton,
    MDTopAppBar,
    MDTopAppBarTitle,
    MDTopAppBarTrailingButtonContainer,
)
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.button import MDButton, MDButtonText
from kivymd.uix.dialog import (
    MDDialog,
    MDDialogButtonContainer,
    MDDialogHeadlineText,
    MDDialogSupportingText,
)
from kivymd.uix.divider import MDDivider
from kivymd.uix.label import MDLabel
from kivymd.uix.list import MDList, MDListItem, MDListItemHeadlineText
from kivymd.uix.navigationbar import MDNavigationBar, MDNavigationItem
from kivymd.uix.progressindicator import MDLinearProgressIndicator
from kivymd.uix.screen import MDScreen
from kivymd.uix.screenmanager import MDScreenManager
from kivymd.uix.scrollview import MDScrollView
from kivymd.uix.snackbar import MDSnackbar, MDSnackbarText
from kivymd.uix.tab import MDTabsCarousel, MDTabsItem, MDTabsItemText, MDTabsPrimary
from kivymd.uix.textfield import MDTextField, MDTextFieldHintText

from app_core import DEFAULT_PORT, ApprovalBridge, RemoteSession, ServerController
from fcp.client import ClientError

APP_TITLE = "FCP - File Copy Protocol"


class ConnectionTab(BoxLayout):
    """Content of one remote-server tab: connect, list files, send a file."""

    def __init__(self, app: "FcpApp", **kwargs):
        super().__init__(orientation="vertical", spacing=dp(8), **kwargs)
        self.app = app
        self.session = RemoteSession()
        self.tab_item: MDTabsItem | None = None

        form = MDBoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        form.bind(minimum_height=form.setter("height"))
        self.host = MDTextField(MDTextFieldHintText(text="Host"), mode="outlined")
        self.host.text = "127.0.0.1"
        self.port = MDTextField(MDTextFieldHintText(text="Port"), mode="outlined")
        self.port.text = str(app.port)
        self.username = MDTextField(MDTextFieldHintText(text="Username"), mode="outlined")
        self.username.text = "demo"
        self.password = MDTextField(MDTextFieldHintText(text="Password"), mode="outlined",
                                    password=True)
        for field in (self.host, self.port, self.username, self.password):
            form.add_widget(field)

        btns = MDBoxLayout(spacing=dp(8), size_hint_y=None, height=dp(48))
        self.connect_btn = MDButton(MDButtonText(text="Connect"), style="filled",
                                    on_release=self.on_connect)
        self.list_btn = MDButton(MDButtonText(text="List files"), style="tonal",
                                 on_release=self.on_list, disabled=True)
        self.send_btn = MDButton(MDButtonText(text="Send file"), style="tonal",
                                 on_release=self.on_send, disabled=True)
        self.disconnect_btn = MDButton(MDButtonText(text="Disconnect"), style="outlined",
                                       on_release=self.on_disconnect, disabled=True)
        for b in (self.connect_btn, self.list_btn, self.send_btn, self.disconnect_btn):
            btns.add_widget(b)

        self.status = MDLabel(text="not connected", font_style="Body", role="medium")
        self.progress = MDLinearProgressIndicator(value=0)
        self.progress.opacity = 0
        self.progress.disabled = True
        self.files = MDList()

        scroll = MDScrollView()
        inner = MDBoxLayout(orientation="vertical", spacing=dp(8),
                            padding=[dp(12), dp(8), dp(12), dp(8)], size_hint_y=None)
        inner.bind(minimum_height=inner.setter("height"))
        for w in (form, btns, self.status, self.progress, self.files):
            inner.add_widget(w)
        scroll.add_widget(inner)
        self.add_widget(scroll)

    def toast(self, msg: str) -> None:
        self.app.toast(msg)

    def on_connect(self, *_):
        try:
            port = int(self.port.text)
        except ValueError:
            self.toast("Port must be a number")
            return
        session = self.session

        def work():
            try:
                name = session.connect(self.host.text.strip(), port,
                                       self.username.text.strip(), self.password.text)
            except (ClientError, OSError) as exc:
                Clock.schedule_once(lambda *_: self._on_connect_failed(exc))
                return
            Clock.schedule_once(lambda *_: self._on_connected(name, port))

        threading.Thread(target=work, daemon=True).start()

    def _on_connect_failed(self, exc):
        self.toast(f"Connect failed: {exc}")

    def _on_connected(self, name, port):
        title = f"{name}@{self.host.text.strip()}:{port}"
        if self.tab_item is not None:
            for child in list(self.tab_item.children):
                if isinstance(child, MDTabsItemText):
                    child.text = title
        self.status.text = f"authenticated as {name!r}"
        self.list_btn.disabled = False
        self.send_btn.disabled = False
        self.disconnect_btn.disabled = False
        self.connect_btn.disabled = True
        self.progress.opacity = 1
        self.progress.disabled = False

    def on_list(self, *_):
        if not self.session.connected:
            return
        session = self.session

        def work():
            try:
                files = session.list_files()
            except (ClientError, OSError) as exc:
                Clock.schedule_once(lambda *_: self.toast(f"List failed: {exc}"))
                return
            Clock.schedule_once(lambda *_: self._on_listed(files))

        threading.Thread(target=work, daemon=True).start()

    def _on_listed(self, files):
        self.files.clear_widgets()
        for f in files:
            self.files.add_widget(
                MDListItem(MDListItemHeadlineText(text=f"{f['name']}  ({f['size']} bytes)")))
        self.status.text = f"{len(files)} file(s) on remote host"

    def on_send(self, *_):
        if not self.session.connected:
            return
        path = self.app.send_path.text.strip()
        if not path:
            self.toast("Enter a file path to send first")
            return
        self.send_btn.disabled = True
        self.status.text = f"sending {Path(path).name} ..."
        session = self.session

        def progress(done, total):
            Clock.schedule_once(lambda *_: setattr(
                self.progress, "value", (done / total * 100) if total else 100))

        def work():
            try:
                res = session.send_file(path, progress=progress)
            except Exception as exc:
                Clock.schedule_once(lambda *_: self._on_sent(None, exc))
                return
            Clock.schedule_once(lambda *_: self._on_sent(res, None))

        threading.Thread(target=work, daemon=True).start()

    def _on_sent(self, result, exc):
        self.send_btn.disabled = False
        if exc is not None:
            self.toast(f"Transfer failed: {exc}")
            self.status.text = "transfer failed"
        else:
            self.progress.value = 100
            self.status.text = (f"sent {result['name']} ({result['size']} bytes, "
                                f"{result['chunks']} chunks) - sha256 verified by receiver")
            self.toast(f"Sent {result['name']} - verified by receiver")

    def on_disconnect(self, *_):
        self.disconnect()
        if self.tab_item is not None:
            for child in list(self.tab_item.children):
                if isinstance(child, MDTabsItemText):
                    child.text = "new client"

    def disconnect(self) -> None:
        self.session.disconnect()
        self.connect_btn.disabled = False
        self.list_btn.disabled = True
        self.send_btn.disabled = True
        self.disconnect_btn.disabled = True
        self.progress.value = 0
        self.progress.opacity = 0
        self.progress.disabled = True
        self.files.clear_widgets()
        self.status.text = "disconnected"


class ServerPanel(MDBoxLayout):
    """The "Server" destination: settings, start/stop, add user, log."""

    def __init__(self, app: "FcpApp", **kwargs):
        super().__init__(orientation="vertical", spacing=dp(8),
                         padding=[dp(12), dp(8), dp(12), dp(8)], **kwargs)
        self.app = app

        self.title = MDLabel(text="FCP Server", font_style="Headline", role="small")
        form = MDBoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        form.bind(minimum_height=form.setter("height"))
        self.port = MDTextField(MDTextFieldHintText(text="Port"), mode="outlined")
        self.port.text = str(app.port)
        self.shared = MDTextField(MDTextFieldHintText(text="Shared dir"), mode="outlined")
        self.shared.text = str(app.default_shared)
        self.downloads = MDTextField(MDTextFieldHintText(text="Downloads dir"), mode="outlined")
        self.downloads.text = str(app.default_downloads)
        self.users = MDTextField(MDTextFieldHintText(text="Users file"), mode="outlined")
        self.users.text = str(app.default_users_file)
        for field in (self.port, self.shared, self.downloads, self.users):
            form.add_widget(field)

        btns = MDBoxLayout(spacing=dp(8), size_hint_y=None, height=dp(48))
        self.start_btn = MDButton(MDButtonText(text="Start server"), style="filled",
                                  on_release=self.on_start)
        self.stop_btn = MDButton(MDButtonText(text="Stop server"), style="outlined",
                                 on_release=self.on_stop, disabled=True)
        add_user = MDButton(MDButtonText(text="Add user"), style="tonal",
                            on_release=self.on_add_user)
        for b in (self.start_btn, self.stop_btn, add_user):
            btns.add_widget(b)

        self.users_label = MDLabel(text="0 users connected", font_style="Body", role="medium")
        self.log = MDLabel(text="", font_style="Body", role="small", halign="left",
                           valign="top")
        self.log.bind(texture_size=lambda inst, val: setattr(inst, "height", val[1]))
        log_scroll = MDScrollView(size_hint_y=1)
        log_scroll.add_widget(self.log)

        for w in (self.title, form, btns, self.users_label, log_scroll):
            self.add_widget(w)

    def on_start(self, *_):
        try:
            port = int(self.port.text)
        except ValueError:
            self.app.toast("Port must be a number")
            return
        self.app.start_server(port, self.shared.text, self.downloads.text, self.users.text)

    def on_stop(self, *_):
        self.app.stop_server()

    def on_add_user(self, *_):
        name = MDTextField(MDTextFieldHintText(text="username"), mode="outlined")
        pw = MDTextField(MDTextFieldHintText(text="password"), mode="outlined", password=True)
        dlg = MDDialog(
            MDDialogHeadlineText(text="Add user"),
            MDDialogSupportingText(text="Create a new account."),
            MDDialogButtonContainer(
                MDButton(MDButtonText(text="Cancel"), style="text",
                         on_release=lambda *_: dlg.dismiss()),
                MDButton(MDButtonText(text="Add"), style="filled",
                         on_release=lambda *_: self._add_user(dlg, name.text, pw.text)),
            ),
        )
        dlg.open()

    def _add_user(self, dlg, username, password):
        dlg.dismiss()
        try:
            self.app.controller.add_user(username.strip(), password)
            self.app.toast(f"user {username.strip()!r} added")
        except (ValueError, AssertionError) as exc:
            self.app.toast(f"error: {exc}")

    def append_log(self, msg: str) -> None:
        self.log.text += msg + "\n"

    def set_running(self, running: bool, desc: str) -> None:
        self.start_btn.disabled = running
        self.stop_btn.disabled = not running
        n = len(self.app.controller.connected_users())
        self.users_label.text = f"Server: {desc} - {n} user{'s' if n != 1 else ''} connected"


class FcpApp(MDApp):
    def __init__(self):
        super().__init__()
        # Material 3 Expressive: dynamic color scheme from the system wallpaper
        # (Android 12+), expressive shapes/motion come from the KivyMD 2.0 widgets.
        self.theme_cls.dynamic_color = True
        self.port = int(os.environ.get("FCP_PORT", str(DEFAULT_PORT)))
        self.controller = ServerController()
        self.bridge: ApprovalBridge = self.controller.bridge
        self.connection_tabs: list[ConnectionTab] = []
        self.last_toast: str | None = None
        base = Path(self.user_data_dir)
        self.default_shared = base / "shared"
        self.default_downloads = base / "Downloads"
        self.default_users_file = base / "users.json"

    def build(self):
        self.title = APP_TITLE
        root = MDScreen()
        layout = MDBoxLayout(orientation="vertical", spacing=0)

        self.appbar = MDTopAppBar(
            MDTopAppBarTitle(text="FCP"),
            MDTopAppBarTrailingButtonContainer(
                MDActionTopAppBarButton(icon="close", on_release=self.on_close_tab),
                MDActionTopAppBarButton(icon="plus", on_release=self.on_add_tab),
            ),
            type="small",
        )
        layout.add_widget(self.appbar)

        self.sm = MDScreenManager()

        connections = MDScreen(name="connections")
        conn_box = MDBoxLayout(orientation="vertical")
        self.tabs = MDTabsPrimary(indicator_transition="out_expo")
        self.tabs_carousel = MDTabsCarousel()
        self.tabs.add_widget(MDDivider())
        self.tabs.add_widget(self.tabs_carousel)
        conn_box.add_widget(self.tabs)
        connections.add_widget(conn_box)
        self.sm.add_widget(connections)

        server_screen = MDScreen(name="server")
        self.server_panel = ServerPanel(self)
        server_screen.add_widget(self.server_panel)
        self.sm.add_widget(server_screen)

        layout.add_widget(self.sm)

        self.navbar = MDNavigationBar(
            MDNavigationItem(icon="lan-connect", text="Connections"),
            MDNavigationItem(icon="server", text="Server"),
            on_switch_tabs=self.on_nav_switch,
        )
        layout.add_widget(self.navbar)

        # a text field on the connections screen doubles as the send-file path
        self.send_path = MDTextField(MDTextFieldHintText(text="File path to send"),
                                     mode="outlined")
        conn_box.add_widget(self.send_path)

        root.add_widget(layout)
        return root

    def on_start(self):
        Clock.schedule_interval(self._poll_approvals, 0.1)
        Clock.schedule_interval(self._drain_events, 0.1)
        self.add_connection_tab()
        self.navbar.set_active_item(self.navbar.children[-1])  # first item added is last child
        Clock.schedule_once(lambda *_: self.start_server(
            self.port, str(self.default_shared), str(self.default_downloads),
            str(self.default_users_file)), 0)

    def on_nav_switch(self, bar, item, *_):
        self.sm.current = "connections" if item.text == "Connections" else "server"

    def on_add_tab(self, *_):
        self.add_connection_tab()

    def on_close_tab(self, *_):
        if not self.connection_tabs:
            return
        current = self.tabs.get_current_tab()
        tab = next((t for t in self.connection_tabs if t.tab_item is current),
                   self.connection_tabs[-1])
        self.remove_connection_tab(tab)

    def add_connection_tab(self) -> ConnectionTab:
        tab = ConnectionTab(self)
        item = MDTabsItem(MDTabsItemText(text="new client"))
        tab.tab_item = item
        self.tabs.add_widget(item)
        self.tabs_carousel.add_widget(tab)
        self.connection_tabs.append(tab)
        self.tabs.switch_tab(item)
        return tab

    def remove_connection_tab(self, tab: ConnectionTab) -> None:
        tab.disconnect()
        if tab.tab_item is not None:
            self.tabs.ids.container.remove_widget(tab.tab_item)
        self.tabs_carousel.remove_widget(tab)
        self.connection_tabs.remove(tab)

    def start_server(self, port: int, shared: str, downloads: str, users_file: str) -> None:
        if self.controller.running:
            return
        self.controller.start(port, shared, downloads, users_file)
        self.server_panel.append_log(
            f"server listening on port {self.controller.server.address[1]}")
        if not self.controller.server.users.usernames():
            self.server_panel.append_log(
                f"WARNING: no users in {Path(users_file).resolve()} yet - "
                "add one via 'Add user' before clients can log in")
        self.server_panel.set_running(True, self.controller.status_text())

    def stop_server(self) -> None:
        self.controller.stop()
        self.server_panel.append_log("server stopped")
        self.server_panel.set_running(False, self.controller.status_text())

    def _poll_approvals(self, *_):
        for item in self.bridge.poll_pending():
            offer, user = item[0], item[1]
            dlg = MDDialog(
                MDDialogHeadlineText(text=f"Incoming transfer from {user}"),
                MDDialogSupportingText(
                    text=f"{offer['name']} ({offer['size']} bytes, {offer['chunks']} chunks)"),
                MDDialogButtonContainer(
                    MDButton(MDButtonText(text="Reject"), style="text",
                             on_release=lambda *_: self._answer(item, dlg, False)),
                    MDButton(MDButtonText(text="Approve"), style="filled",
                             on_release=lambda *_: self._answer(item, dlg, True)),
                ),
            )
            dlg.open()

    def _answer(self, item, dlg, accept: bool) -> None:
        dlg.dismiss()
        self.bridge.answer(item, accept)

    def _drain_events(self, *_):
        for msg in self.controller.drain_events():
            self.server_panel.append_log(msg)
        if self.controller.running:
            self.server_panel.set_running(True, self.controller.status_text())

    def toast(self, msg: str) -> None:
        self.last_toast = msg
        if Window is not None:
            MDSnackbar(MDSnackbarText(text=msg)).open()

    def on_stop(self):
        self.stop_server()


def main() -> int:
    FcpApp().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

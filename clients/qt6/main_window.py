"""Main window: Qt6 desktop app for Host A (multiple server tabs) with the
Host B server auto-started in the background.

Top tabs: one per connected remote server plus a permanent "+" tab to open
more.  The bottom-right status button shows "Server: ON :port / OFF" and
opens the server dialog when clicked.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMainWindow, QPushButton, QTabWidget, QWidget

from connection_tab import NewServerTab, ServerConnectionTab
from server_dialog import ServerDialog
from theme import GREEN, RED


class MainWindow(QMainWindow):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("FCP - File Copy Protocol")
        self.resize(780, 600)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self._plus_tab = NewServerTab(on_new=self.add_connection)
        self.tabs.addTab(self._plus_tab, "+")
        self.setCentralWidget(self.tabs)

        # bottom-right server status button: opens the server dialog
        self.server_dialog = ServerDialog(self)
        self.statusBar().showMessage("ready")
        self.server_status_btn = QPushButton("Server: OFF")
        self.server_status_btn.setStyleSheet(
            f"color: {RED}; font-weight: 600; padding: 2px 10px;")
        self.server_status_btn.setFlat(True)
        self.server_status_btn.setToolTip("Open the FCP server dialog (Host B)")
        self.server_status_btn.clicked.connect(self.open_server_dialog)
        self.statusBar().addPermanentWidget(self.server_status_btn)
        self.server_dialog.server_state_changed.connect(self._update_server_status)

        # auto-start the server once the event loop is running
        QTimer.singleShot(0, self.server_dialog.auto_start)

    def open_server_dialog(self) -> None:
        self.server_dialog.show()
        self.server_dialog.raise_()
        self.server_dialog.activateWindow()

    def add_connection(self) -> None:
        """Open a new tab to connect to another server."""
        tab = ServerConnectionTab()
        tab.connected.connect(lambda title, t=tab: self._rename_tab(t, title))
        tab.disconnected.connect(lambda t=tab: self._rename_tab(t, "new server"))
        index = self.tabs.count() - 1  # before the "+" tab
        self.tabs.insertTab(index, tab, "new server")
        self.tabs.setCurrentIndex(index)

    def _close_tab(self, index: int) -> None:
        """Close a server tab: disconnect gracefully; the '+' tab stays."""
        w = self.tabs.widget(index)
        if w is self._plus_tab or w is None:
            return
        if isinstance(w, ServerConnectionTab):
            w.disconnect()
        self.tabs.removeTab(index)

    def _rename_tab(self, tab: QWidget, title: str) -> None:
        i = self.tabs.indexOf(tab)
        if i >= 0:
            self.tabs.setTabText(i, title)

    def _update_server_status(self, running: bool, desc: str) -> None:
        color = GREEN if running else RED
        self.server_status_btn.setText(f"Server: {desc}")
        self.server_status_btn.setStyleSheet(
            f"color: {color}; font-weight: 600; padding: 2px 10px;")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.server_dialog.stop_server()
        self.server_dialog.close()
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, ServerConnectionTab):
                w.close_session()
        super().closeEvent(event)

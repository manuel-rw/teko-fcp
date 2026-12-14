"""Main window: one Qt6 desktop app serving both Host A and Host B.

Top tabs: the local server (Host B, auto-started on launch) followed by one
tab per connected remote server; a permanent "+" tab opens more connections.
The server state is shown as a permanent indicator bottom right in the status
bar.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QMainWindow, QTabWidget, QWidget

from connection_tab import NewServerTab, ServerConnectionTab
from server_tab import ServerTab
from theme import GREEN, RED


class MainWindow(QMainWindow):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("FCP - File Copy Protocol")
        self.resize(780, 600)

        self.tabs = QTabWidget()
        self.server_tab = ServerTab()
        self.tabs.addTab(self.server_tab, "Server (Host B)")
        self._plus_tab = NewServerTab(on_new=self.add_connection)
        self.tabs.addTab(self._plus_tab, "+")
        self.setCentralWidget(self.tabs)

        # bottom-right server status indicator in the status bar
        self.statusBar().showMessage("ready")
        self.server_status = QLabel("Server: OFF")
        self.server_status.setStyleSheet(f"color: {RED}; font-weight: 600; padding-right: 10px;")
        self.statusBar().addPermanentWidget(self.server_status)
        self.server_tab.server_state_changed.connect(self._update_server_status)

        # auto-start the server once the event loop is running
        QTimer.singleShot(0, self.server_tab.auto_start)

    def add_connection(self) -> None:
        """Open a new tab to connect to another server."""
        tab = ServerConnectionTab()
        tab.connected.connect(lambda title, t=tab: self._rename_tab(t, title))
        index = self.tabs.count() - 1  # before the "+" tab
        self.tabs.insertTab(index, tab, "new server")
        self.tabs.setCurrentIndex(index)

    def _rename_tab(self, tab: QWidget, title: str) -> None:
        i = self.tabs.indexOf(tab)
        if i >= 0:
            self.tabs.setTabText(i, title)

    def _update_server_status(self, running: bool, desc: str) -> None:
        color = GREEN if running else RED
        self.server_status.setText(f"Server: {desc}")
        self.server_status.setStyleSheet(f"color: {color}; font-weight: 600; padding-right: 10px;")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.server_tab.stop_server()
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, ServerConnectionTab):
                w.close_session()
        super().closeEvent(event)

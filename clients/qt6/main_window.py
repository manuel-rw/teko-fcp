"""Main window: one Qt6 desktop app serving both Host A and Host B."""

from __future__ import annotations

from PySide6.QtWidgets import QMainWindow, QTabWidget, QWidget

from client_tab import ClientTab
from server_tab import ServerTab


class MainWindow(QMainWindow):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("FCP - File Copy Protocol")
        self.resize(720, 560)
        tabs = QTabWidget()
        self.server_tab = ServerTab()
        self.client_tab = ClientTab()
        tabs.addTab(self.server_tab, "Server (Host B)")
        tabs.addTab(self.client_tab, "Client (Host A)")
        self.setCentralWidget(tabs)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.server_tab.stop_server()
        if self.client_tab.client:
            self.client_tab.client.close()
        super().closeEvent(event)

"""Server dialog (Host B role): opened by clicking the "Server ON/OFF"
status button in the bottom right of the main window.

Runs the FCP server library; incoming transfer offers are approved in a
QMessageBox dialog via QtApprovalBridge.
"""

from __future__ import annotations

import queue
from pathlib import Path

from PySide6.QtCore import Signal, QTimer
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
)

from fcp.server import FCPServer
from fcp.users import UserStore

from bridge import QtApprovalBridge

DEFAULT_PORT = 5000


class ServerDialog(QDialog):
    # emitted whenever the server starts/stops: (running, "ON :5000" / "OFF")
    server_state_changed = Signal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("FCP Server (Host B)")
        self.resize(560, 480)
        self.server: FCPServer | None = None
        self.bridge = QtApprovalBridge(self)
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(100)
        self._log_timer.timeout.connect(self._drain_events)

        box = QGroupBox("Server settings")
        form = QFormLayout()
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(DEFAULT_PORT)
        form.addRow("Port:", self.port)

        self.shared_dir = QLineEdit("shared")
        browse_shared = QPushButton("...")
        browse_shared.clicked.connect(lambda: self._pick_dir(self.shared_dir))
        row = QHBoxLayout()
        row.addWidget(self.shared_dir, 1)
        row.addWidget(browse_shared)
        form.addRow("Shared dir:", row)

        self.download_dir = QLineEdit(str(Path.home() / "Downloads"))
        browse_dl = QPushButton("...")
        browse_dl.clicked.connect(lambda: self._pick_dir(self.download_dir))
        row = QHBoxLayout()
        row.addWidget(self.download_dir, 1)
        row.addWidget(browse_dl)
        form.addRow("Downloads:", row)

        self.users_file = QLineEdit("users.json")
        form.addRow("Users file:", self.users_file)
        box.setLayout(form)

        buttons = QHBoxLayout()
        self.start_btn = QPushButton("Start server")
        self.start_btn.clicked.connect(self.start_server)
        self.stop_btn = QPushButton("Stop server")
        self.stop_btn.clicked.connect(self.stop_server)
        self.stop_btn.setEnabled(False)
        add_user_btn = QPushButton("Add user...")
        add_user_btn.clicked.connect(self.add_user)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.stop_btn)
        buttons.addWidget(add_user_btn)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)

        layout = QVBoxLayout(self)
        layout.addWidget(box)
        layout.addLayout(buttons)
        layout.addWidget(self.log, 1)

    def _pick_dir(self, line: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose directory", line.text())
        if path:
            line.setText(path)

    def _append_log(self, msg: str) -> None:
        self.log.appendPlainText(msg)

    def _drain_events(self) -> None:
        if self.server is None:
            return
        while True:
            try:
                self._append_log(self.server.events.get_nowait())
            except queue.Empty:
                return

    def auto_start(self) -> None:
        """Start the server with the current field defaults (no prompts)."""
        try:
            self._start(auto=True)
        except OSError as exc:
            self._append_log(f"auto-start failed: {exc}")
            self.server_state_changed.emit(False, "OFF")

    def start_server(self) -> None:
        if self.server and self.server.running:
            QMessageBox.information(self, "FCP", "Server already running.")
            return
        self._start(auto=False)

    def _start(self, auto: bool) -> None:
        users_path = Path(self.users_file.text())
        users = UserStore(users_path)
        if not users.usernames():
            if auto and not users_path.exists():
                users.add_user("demo", "demo123")
                self._append_log(f"created {users_path.resolve()} with demo account "
                                 "'demo' / 'demo123' - change it via 'Add user...'")
            else:
                self._append_log(f"WARNING: no users in {users_path.resolve()} yet - "
                                 "add one via 'Add user...' before clients can log in")
        else:
            self._append_log(f"users file: {users_path.resolve()} "
                             f"(known users: {', '.join(users.usernames())})")
        self.server = FCPServer(
            "0.0.0.0", self.port.value(),
            shared_dir=self.shared_dir.text(), users=users,
            download_dir=self.download_dir.text(), approve=self.bridge.callback,
        )
        self.server.start()
        self._log_timer.start()
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        port = self.server.address[1]
        self._append_log(f"server listening on port {port}")
        self.server_state_changed.emit(True, f"ON :{port}")

    def stop_server(self) -> None:
        if self.server:
            self.server.stop()
            self.server = None
        self._log_timer.stop()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._append_log("server stopped")
        self.server_state_changed.emit(False, "OFF")

    def add_user(self) -> None:
        name, ok = QInputDialog.getText(self, "Add user", "Username:")
        if not ok or not name.strip():
            return
        pw, ok = QInputDialog.getText(self, "Add user", "Password:",
                                      echo=QLineEdit.EchoMode.Password)
        if not ok or not pw:
            return
        users = UserStore(self.users_file.text())
        try:
            users.add_user(name.strip(), pw)
        except ValueError as exc:
            QMessageBox.warning(self, "FCP", str(exc))
            return
        self._append_log(f"user {name.strip()!r} added to {self.users_file.text()}")

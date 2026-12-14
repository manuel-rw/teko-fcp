"""Per-server connection tabs (Host A role).

Each connected server gets its own tab at the top of the main window:
a connection form on top, and once authenticated a file list plus a
"Send file..." button.  The "+" tab opens additional connection tabs.
"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from fcp.client import ClientError, FCPClient

DEFAULT_PORT = 5000


class _WorkerSignals(QObject):
    progress = Signal(int, int)   # chunks done, chunks total
    finished = Signal(object)     # result dict or exception


class ServerConnectionTab(QWidget):
    """One tab per remote server: connect, list its files, send files to it."""

    connected = Signal(str)    # tab title, e.g. "demo@127.0.0.1:5000"
    disconnected = Signal()     # session closed gracefully

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.client: FCPClient | None = None

        box = QGroupBox("Connect to server")
        form = QFormLayout()
        self.host = QLineEdit("127.0.0.1")
        self.port = QLineEdit(str(DEFAULT_PORT))
        self.username = QLineEdit("demo")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Host:", self.host)
        form.addRow("Port:", self.port)
        form.addRow("Username:", self.username)
        form.addRow("Password:", self.password)
        box.setLayout(form)

        buttons = QHBoxLayout()
        self.connect_btn = QPushButton("Connect && authenticate")
        self.connect_btn.clicked.connect(self.connect)
        self.list_btn = QPushButton("List remote files")
        self.list_btn.clicked.connect(self.list_files)
        self.list_btn.setEnabled(False)
        self.send_btn = QPushButton("Send file...")
        self.send_btn.clicked.connect(self.send_file)
        self.send_btn.setEnabled(False)
        self.disconnect_btn = QPushButton("Disconnect")
        self.disconnect_btn.clicked.connect(self.disconnect)
        self.disconnect_btn.setEnabled(False)
        buttons.addWidget(self.connect_btn)
        buttons.addWidget(self.list_btn)
        buttons.addWidget(self.send_btn)
        buttons.addWidget(self.disconnect_btn)

        self.files_table = QTableWidget(0, 2)
        self.files_table.setHorizontalHeaderLabels(["name", "size"])
        self.files_table.horizontalHeader().setStretchLastSection(True)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status = QLabel("not connected")

        layout = QVBoxLayout(self)
        layout.addWidget(box)
        layout.addLayout(buttons)
        layout.addWidget(self.files_table, 1)
        layout.addWidget(self.progress)
        layout.addWidget(self.status)

    def _set_status(self, msg: str) -> None:
        self.status.setText(msg)

    def connect(self) -> None:
        try:
            port = int(self.port.text())
        except ValueError:
            QMessageBox.warning(self, "FCP", "Port must be a number.")
            return
        self.client = FCPClient(self.host.text().strip(), port)
        try:
            name = self.client.authenticate(self.username.text().strip(), self.password.text())
        except (ClientError, OSError) as exc:
            QMessageBox.critical(self, "FCP", f"Connect failed: {exc}")
            self.client.close()
            self.client = None
            return
        title = f"{name}@{self.host.text().strip()}:{port}"
        self._set_status(f"authenticated as {name!r} on {title}")
        self.list_btn.setEnabled(True)
        self.send_btn.setEnabled(True)
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(True)
        self.connected.emit(title)

    def disconnect(self) -> None:
        """Gracefully close the session with this server."""
        self.close_session()
        self.files_table.setRowCount(0)
        self.progress.setValue(0)
        self.list_btn.setEnabled(False)
        self.send_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(False)
        self.connect_btn.setEnabled(True)
        self._set_status("disconnected")
        self.disconnected.emit()

    def list_files(self) -> None:
        if not self.client or not self.client.session_id:
            return
        try:
            files = self.client.list_files()
        except (ClientError, OSError) as exc:
            QMessageBox.critical(self, "FCP", f"List failed: {exc}")
            return
        self.files_table.setRowCount(0)
        for f in files:
            row = self.files_table.rowCount()
            self.files_table.insertRow(row)
            self.files_table.setItem(row, 0, QTableWidgetItem(f["name"]))
            self.files_table.setItem(row, 1, QTableWidgetItem(str(f["size"])))
        self._set_status(f"{len(files)} file(s) on remote host")

    def send_file(self) -> None:
        if not self.client or not self.client.session_id:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose file to send")
        if not path:
            return
        self.send_btn.setEnabled(False)
        self._set_status(f"sending {Path(path).name} ...")

        signals = _WorkerSignals()
        signals.progress.connect(self._on_progress)
        signals.finished.connect(self._on_finished)
        client = self.client

        def work() -> None:
            try:
                result = client.send_file(
                    path, progress=lambda d, t: signals.progress.emit(d, t))
                signals.finished.emit(result)
            except Exception as exc:
                signals.finished.emit(exc)

        threading.Thread(target=work, daemon=True).start()
        self._worker_signals = signals  # keep alive

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setValue(int(100 * done / total) if total else 100)

    def _on_finished(self, result) -> None:
        self.send_btn.setEnabled(True)
        if isinstance(result, Exception):
            QMessageBox.warning(self, "FCP", f"Transfer failed: {result}")
            self._set_status("transfer failed")
        else:
            self.progress.setValue(100)
            self._set_status(
                f"sent {result['name']} ({result['size']} bytes, "
                f"{result['chunks']} chunks) - sha256 verified by receiver")

    def close_session(self) -> None:
        if self.client:
            self.client.close()
            self.client = None


class NewServerTab(QWidget):
    """The permanent '+' tab: opens another server connection tab."""

    def __init__(self, on_new, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        label = QLabel("Connect to another FCP server in a new tab:")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn = QPushButton("New server connection...")
        btn.setMaximumWidth(240)
        btn.clicked.connect(on_new)
        layout.addWidget(label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(1)

"""Qt bridge between the FCP server library and the GUI thread.

The server library calls ``QtApprovalBridge.callback`` from its listener
thread and blocks until the GUI answers.  A QTimer in the GUI thread polls
the pending queue and shows the approval dialog (QMessageBox).
"""

from __future__ import annotations

import queue
import threading

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox


class QtApprovalBridge(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.pending: "queue.Queue[tuple[dict, str, threading.Event, dict]]" = queue.Queue()
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    def callback(self, offer: dict, user: str) -> bool:
        """Called from the server listener thread; blocks for the GUI verdict."""
        done = threading.Event()
        answer: dict = {}
        self.pending.put((offer, user, done, answer))
        done.wait()
        return bool(answer.get("accept"))

    def _poll(self) -> None:
        """Runs in the GUI thread: show one approval dialog per pending offer."""
        while True:
            try:
                offer, user, done, answer = self.pending.get_nowait()
            except queue.Empty:
                return
            text = (
                f"Incoming transfer from user {user!r}:\n\n"
                f"{offer['name']}  ({offer['size']} bytes, {offer['chunks']} chunks)\n\n"
                "Approve this transfer?"
            )
            reply = QMessageBox.question(
                None, "Incoming file transfer", text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            answer["accept"] = reply == QMessageBox.StandardButton.Yes
            done.set()

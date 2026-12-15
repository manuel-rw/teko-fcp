"""UI-free core of the FCP Android client.

Everything in this module works without Kivy/KivyMD so it can be unit-tested
headless (see test_core.py).  The KivyMD UI in fcp_android.py is a thin layer
on top of these classes:

- :class:`ApprovalBridge` -- the blocking ``approve`` callback handed to
  :class:`fcp.server.FCPServer`, marshalled to the UI thread through a queue
  (same contract as the GTK client's ApprovalBridge).
- :class:`ServerController` -- owns the FCPServer and its settings.
- :class:`RemoteSession` -- one authenticated connection to a remote server.
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path

from fcp.client import FCPClient
from fcp.server import FCPServer
from fcp.users import UserStore

DEFAULT_PORT = 5000

# one pending approval request: (offer dict, username, threading.Event, answer dict)
ApprovalRequest = "tuple[dict, str, threading.Event, dict]"


class ApprovalBridge:
    """Server library callback -> UI dialog, without any UI dependency.

    The server calls :meth:`callback` from its listener thread and blocks
    until the UI thread answers via :meth:`answer`.  The UI polls
    :meth:`poll_pending` (e.g. from a Kivy Clock interval) and shows one
    dialog per pending request.
    """

    def __init__(self) -> None:
        self.pending: "queue.Queue[ApprovalRequest]" = queue.Queue()

    def callback(self, offer: dict, user: str) -> bool:
        done = threading.Event()
        answer: dict = {}
        self.pending.put((offer, user, done, answer))
        done.wait()
        return bool(answer.get("accept"))

    def poll_pending(self) -> "list[ApprovalRequest]":
        items: list[ApprovalRequest] = []
        while True:
            try:
                items.append(self.pending.get_nowait())
            except queue.Empty:
                return items

    def answer(self, item: "ApprovalRequest", accept: bool) -> None:
        _offer, _user, done, answer = item
        answer["accept"] = accept
        done.set()


class ServerController:
    """Owns the FCPServer (receiver role) and its configuration."""

    def __init__(self) -> None:
        self.server: FCPServer | None = None
        self.bridge = ApprovalBridge()
        self.users_file: Path | None = None

    def start(self, port: int, shared_dir: str | Path, download_dir: str | Path,
              users_file: str | Path) -> None:
        if self.server and self.server.running:
            return
        self.users_file = Path(users_file)
        users = UserStore(self.users_file)
        self.server = FCPServer("0.0.0.0", port, shared_dir=shared_dir, users=users,
                                download_dir=download_dir, approve=self.bridge.callback)
        self.server.start()

    def stop(self) -> None:
        if self.server:
            self.server.stop()
            self.server = None

    @property
    def running(self) -> bool:
        return self.server is not None and self.server.running

    def status_text(self) -> str:
        if self.running:
            return f"ON :{self.server.address[1]}"
        return "OFF"

    def connected_users(self) -> list[str]:
        if not self.running:
            return []
        return self.server.connected_users()

    def drain_events(self) -> list[str]:
        if not self.server:
            return []
        events: list[str] = []
        while True:
            try:
                events.append(self.server.events.get_nowait())
            except queue.Empty:
                return events

    def add_user(self, username: str, password: str) -> None:
        assert self.users_file is not None
        UserStore(self.users_file).add_user(username, password)


class RemoteSession:
    """One authenticated client connection to a remote FCP server.

    All network methods are blocking; the UI runs them on a worker thread
    and marshals results back with its own scheduler (Kivy Clock).
    """

    def __init__(self) -> None:
        self.client: FCPClient | None = None

    @property
    def connected(self) -> bool:
        return self.client is not None and bool(self.client.session_id)

    def connect(self, host: str, port: int, username: str, password: str) -> str:
        client = FCPClient(host, port)
        try:
            name = client.authenticate(username, password)
        except Exception:
            client.close()
            raise
        self.client = client
        return name

    def list_files(self) -> list[dict]:
        if not self.connected:
            raise RuntimeError("not connected")
        return self.client.list_files()

    def send_file(self, path: str | Path, progress=None) -> dict:
        if not self.connected:
            raise RuntimeError("not connected")
        return self.client.send_file(path, progress=progress)

    def disconnect(self) -> None:
        if self.client:
            self.client.close()
            self.client = None

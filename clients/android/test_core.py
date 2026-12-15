#!/usr/bin/env python3
"""Headless test for the UI-free core of the Android client (app_core.py).

Runs anywhere (no Kivy, no display):

    python3 test_core.py

Verifies: the ApprovalBridge blocks the server thread until the "UI" thread
answers, ServerController auto-starts and reports status, and a real loopback
FCP transfer works end to end (authenticate, list, send, sha256-verified file
in the download dir).
"""

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root: fcp package
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app_core import ApprovalBridge, ServerController
from fcp.client import FCPClient
from fcp.users import UserStore


def test_approval_bridge() -> None:
    bridge = ApprovalBridge()
    offer = {"id": "x", "name": "a.bin", "size": 3, "sha256": "0" * 64, "chunks": 1}
    result: dict = {}

    def server_side():
        result["accept"] = bridge.callback(offer, "demo")

    t = threading.Thread(target=server_side)
    t.start()
    time.sleep(0.1)
    assert t.is_alive(), "callback must block until answered"
    pending = bridge.poll_pending()
    assert len(pending) == 1 and pending[0][0]["name"] == "a.bin" and pending[0][1] == "demo"
    assert bridge.poll_pending() == [], "queue must be drained"
    bridge.answer(pending[0], True)
    t.join(timeout=2)
    assert not t.is_alive() and result["accept"] is True
    print("approval bridge: OK")


def test_loopback_transfer() -> None:
    tmp = Path(tempfile.mkdtemp())
    shared = tmp / "shared"
    downloads = tmp / "Downloads"
    shared.mkdir()
    downloads.mkdir()
    (shared / "hello.txt").write_bytes(b"hi from android core")
    users_file = tmp / "users.json"
    UserStore(users_file).add_user("demo", "demo123")
    payload = tmp / "payload.bin"
    payload.write_bytes(os.urandom(20000))

    controller = ServerController()
    port = 5061
    controller.start(port, shared, downloads, users_file)
    assert controller.running
    assert controller.status_text() == f"ON :{port}", controller.status_text()

    # auto-accept approvals from a helper thread, like the UI dialog would
    stop = threading.Event()

    def auto_accept():
        while not stop.is_set():
            for item in controller.bridge.poll_pending():
                controller.bridge.answer(item, True)
            time.sleep(0.02)

    accepter = threading.Thread(target=auto_accept, daemon=True)
    accepter.start()
    try:
        client = FCPClient("127.0.0.1", port, timeout=2.0)
        assert client.authenticate("demo", "demo123") == "demo"
        assert client.list_files() == [{"name": "hello.txt", "size": 20}]
        info = client.send_file(payload)
        assert info["chunks"] == 15, info
        client.close()
        received = downloads / "payload.bin"
        assert received.exists(), "file was not stored"
        assert received.read_bytes() == payload.read_bytes()
        deadline = time.monotonic() + 3
        while not controller.connected_users() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert controller.connected_users() == ["demo"]
        events = controller.drain_events()
        assert any("authenticated" in e for e in events), events
        controller.stop()
        assert not controller.running and controller.status_text() == "OFF"
    finally:
        stop.set()
        accepter.join(timeout=2)
    print("loopback transfer via ServerController: OK")


def main() -> int:
    test_approval_bridge()
    test_loopback_transfer()
    print("ANDROID CORE TEST OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

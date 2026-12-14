"""FCP client library (Client role).

Reusable, UI-free wrapper around a UDP socket speaking FCP to a peer::

    client = FCPClient("127.0.0.1", 5000)
    client.authenticate("demo", "demo123")
    print(client.list_files())
    client.send_file("report.pdf")
"""

from __future__ import annotations

import json
import secrets
import socket
import time
from pathlib import Path
from typing import Optional

from .protocol import (
    CHUNK_SIZE,
    DEFAULT_TIMEOUT,
    DEFAULT_WINDOW_SIZE,
    MessageType,
    Packet,
    count_chunks,
    make_packet,
    sha256_file,
)
from .transfer import send_file
from .users import auth_proof, login_key


class ClientError(Exception):
    pass


class TransferRejected(ClientError):
    """The receiving host declined the file offer."""


class FCPClient:
    def __init__(self, host: str, port: int, timeout: float = DEFAULT_TIMEOUT):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.session_id = 0
        self.username: Optional[str] = None
        self._sock: Optional[socket.socket] = None

    def connect(self) -> None:
        if self._sock is None:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.settimeout(self.timeout)

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        self.session_id = 0
        self.username = None

    def _drain(self) -> None:
        """Discard stale datagrams left in the socket buffer by earlier
        exchanges (e.g. ERROR replies to retransmitted packets)."""
        assert self._sock is not None
        self._sock.setblocking(False)
        try:
            while True:
                self._sock.recvfrom(65535)
        except (BlockingIOError, OSError):
            pass
        finally:
            self._sock.setblocking(True)

    def _request(self, pkt: Packet, expect: tuple[MessageType, ...],
                 wait: Optional[float] = None) -> Packet:
        """Send a control packet and wait up to *wait* seconds for a reply of an
        expected type, skipping stale/unrelated packets. UDP may lose the request
        or the reply, so the request is re-sent every ``timeout`` seconds."""
        self.connect()
        assert self._sock is not None
        self._drain()
        deadline = time.monotonic() + (wait or max(self.timeout * 20, 5.0))
        while (remaining := deadline - time.monotonic()) > 0:
            self._sock.sendto(pkt.encode(), (self.host, self.port))
            self._sock.settimeout(min(self.timeout, remaining))
            try:
                reply = Packet.decode(self._sock.recvfrom(65535)[0])
            except (socket.timeout, ValueError):
                continue
            except ConnectionResetError:  # Windows reports a closed port this way
                raise ClientError(f"nothing is listening on {self.host}:{self.port}") from None
            if reply.msg_type in expect:
                return reply
        raise ClientError("peer did not answer in time")

    def authenticate(self, username: str, password: str) -> str:
        """Challenge-response login: the password never leaves this host."""
        reply = self._request(make_packet(MessageType.CHALLENGE_REQ,
                                          json.dumps({"user": username}).encode("utf-8")),
                              (MessageType.CHALLENGE,))
        challenge = json.loads(reply.payload.decode("utf-8"))
        proof = auth_proof(login_key(password, challenge["salt"]), challenge["nonce"])
        answer = {"user": username, "nonce": challenge["nonce"], "proof": proof}
        reply = self._request(make_packet(MessageType.AUTH, json.dumps(answer).encode("utf-8")),
                              (MessageType.AUTH_OK, MessageType.AUTH_FAIL))
        if reply.msg_type == MessageType.AUTH_FAIL:
            raise ClientError(reply.payload.decode(errors="replace"))
        self.session_id = reply.session_id
        self.username = reply.payload.decode("utf-8")
        return self.username

    def list_files(self) -> list[dict]:
        if not self.session_id:
            raise ClientError("not authenticated")
        reply = self._request(make_packet(MessageType.LIST_REQ, b"",
                                         session_id=self.session_id),
                              (MessageType.LIST_RESP, MessageType.AUTH_FAIL))
        if reply.msg_type == MessageType.AUTH_FAIL:
            self.session_id = 0
            raise ClientError("session expired, authenticate again")
        if reply.msg_type != MessageType.LIST_RESP:
            raise ClientError(f"unexpected reply: {reply.msg_type.name}")
        return json.loads(reply.payload.decode("utf-8"))

    def offer_file(self, path: str | Path, approve_timeout: float = 300.0) -> dict:
        """Announce a file to the peer; returns the offer dict on acceptance.

        Waiting for FILE_ACCEPT can take arbitrarily long because the
        receiving user approves the transfer in a dialog, so the offer is
        resent until *approve_timeout* elapses in total.
        """
        if not self.session_id:
            raise ClientError("not authenticated")
        path = Path(path)
        offer = {
            "id": secrets.token_hex(8),  # tells re-sent copies apart from a new offer
            "name": path.name,
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
            "chunks": count_chunks(path, CHUNK_SIZE),
        }
        reply = self._request(make_packet(MessageType.FILE_OFFER,
                                          json.dumps(offer).encode("utf-8"),
                                          session_id=self.session_id),
                              (MessageType.FILE_ACCEPT, MessageType.FILE_REJECT,
                               MessageType.AUTH_FAIL),
                              approve_timeout)
        if reply.msg_type == MessageType.AUTH_FAIL:
            self.session_id = 0
            raise ClientError("session expired, authenticate again")
        if reply.msg_type == MessageType.FILE_REJECT:
            raise TransferRejected("transfer rejected: " + reply.payload.decode(errors="replace"))
        return offer

    def send_file(self, path: str | Path, progress=None,
                  window_size: int = DEFAULT_WINDOW_SIZE) -> dict:
        """Offer and send *path*; returns the offer (name, size, sha256, chunks)."""
        self.connect()
        offer = self.offer_file(path)
        assert self._sock is not None
        send_file(self._sock, (self.host, self.port), path, self.session_id,
                  window_size=window_size, progress=progress)
        return offer

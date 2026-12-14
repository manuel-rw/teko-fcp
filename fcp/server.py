"""FCP server library (Server role).

This module is a reusable library with no UI of its own.  Embed it in any
application and supply an ``approve`` callback to decide whether incoming
file offers are accepted.  Log/event messages are pushed onto
``server.events`` (a :class:`queue.Queue`) so a UI can display them.

Typical use::

    server = FCPServer("0.0.0.0", 5000, shared_dir="shared",
                       users=UserStore("users.json"),
                       download_dir=Path.home() / "Downloads",
                       approve=lambda offer, user: True)
    server.start()
    ...
    server.stop()
"""

from __future__ import annotations

import json
import queue
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .protocol import (
    CHUNK_SIZE,
    DEFAULT_TIMEOUT,
    MessageType,
    Packet,
    make_packet,
    new_session_id,
)
from .transfer import ChunkAssembler, recv_chunks
from .users import UserStore

ApproveCallback = Callable[[dict, str], bool]

CHALLENGE_TIMEOUT = 30.0     # seconds a login challenge can be answered
# shortcut: session ids travel in clear text, so an eavesdropper can use one until it
# expires; sign every packet with an HMAC session key if the network is untrusted
SESSION_TIMEOUT = 30 * 60.0  # idle seconds before a session expires


class FCPServer:
    """Reusable UDP server for the File Copy Protocol.

    Parameters:
        host, port: bind address of the UDP socket.
        shared_dir: directory whose files are listed to authenticated clients.
        users: :class:`UserStore` used for authentication.
        download_dir: where accepted incoming files are stored.
        approve: blocking callback ``(offer_dict, username) -> bool`` invoked
            for every FILE_OFFER; the transfer proceeds only on ``True``.
        chunk_size: chunk size advertised/used for incoming transfers.
    """

    def __init__(
        self,
        host: str,
        port: int,
        shared_dir: str | Path,
        users: UserStore,
        download_dir: str | Path,
        approve: Optional[ApproveCallback] = None,
        chunk_size: int = CHUNK_SIZE,
    ):
        self.host = host
        self.port = port
        self.shared_dir = Path(shared_dir)
        self.users = users
        self.download_dir = Path(download_dir)
        self.approve = approve or (lambda offer, user: True)
        self.chunk_size = chunk_size

        self.events: "queue.Queue[str]" = queue.Queue()
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        # session id -> (user, last activity); the lock guards it because
        # connected_users() is called from UI threads
        self._sessions: dict[int, tuple[str, float]] = {}
        self._lock = threading.Lock()
        # listener thread only: nonce -> (user, expires at, session id once answered)
        self._challenges: dict[str, tuple[str, float, Optional[int]]] = {}
        # listener thread only: session -> (id of its last offer, the answer it got)
        self._offers: dict[int, tuple[str, Packet]] = {}

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def connected_users(self) -> list[str]:
        """Usernames with a currently valid session (safe to call from any thread)."""
        now = time.monotonic()
        with self._lock:
            return sorted({user for user, seen in self._sessions.values()
                           if now - seen <= SESSION_TIMEOUT})

    @property
    def address(self) -> tuple[str, int]:
        if self._sock is None:
            return (self.host, self.port)
        return self._sock.getsockname()[:2]

    def start(self) -> None:
        if self.running:
            return
        self.shared_dir.mkdir(parents=True, exist_ok=True)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((self.host, self.port))
        self._sock.settimeout(0.2)
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen, daemon=True)
        self._thread.start()
        self._log(f"server listening on {self.address[0]}:{self.address[1]}")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        self._log("server stopped")

    def _log(self, msg: str) -> None:
        self.events.put(msg)

    def _listen(self) -> None:
        sock = self._sock
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue  # Windows: an earlier reply hit a closed port; not our socket's fault
            except OSError:
                break
            try:
                pkt = Packet.decode(data)
            except ValueError:
                self._log(f"dropped malformed packet from {addr[0]}:{addr[1]}")
                continue
            try:
                self._dispatch(pkt, addr)
            except Exception as exc:  # never let one request kill the listener
                self._log(f"error handling {pkt.msg_type.name} from {addr}: {exc}")

    def _dispatch(self, pkt: Packet, addr: tuple[str, int]) -> None:
        if pkt.msg_type == MessageType.CHALLENGE_REQ:
            self._handle_challenge(pkt, addr)
        elif pkt.msg_type == MessageType.AUTH:
            self._handle_auth(pkt, addr)
        elif pkt.msg_type == MessageType.LIST_REQ:
            self._handle_list(pkt, addr)
        elif pkt.msg_type == MessageType.FILE_OFFER:
            self._handle_offer(pkt, addr)
        elif pkt.msg_type == MessageType.TRANSFER_DONE:
            # stale retransmit of TRANSFER_DONE: answer idempotently
            self._reply(addr, make_packet(MessageType.DONE_ACK, b"",
                                          session_id=pkt.session_id))
        elif pkt.msg_type in (MessageType.CHUNK, MessageType.CHUNK_ACK,
                              MessageType.DONE_ACK):
            pass  # stale duplicate of a transfer-phase packet: ignore
        else:
            self._reply(addr, make_packet(MessageType.ERROR, b"unexpected message type"))

    def _require_session(self, pkt: Packet, addr: tuple[str, int]) -> Optional[str]:
        now = time.monotonic()
        with self._lock:
            user, seen = self._sessions.get(pkt.session_id, (None, 0.0))
            if user is not None and now - seen <= SESSION_TIMEOUT:
                self._sessions[pkt.session_id] = (user, now)  # activity keeps it alive
                return user
        self._reply(addr, make_packet(MessageType.AUTH_FAIL,
                                      b"not authenticated", pkt.session_id))
        return None

    def _handle_challenge(self, pkt: Packet, addr: tuple[str, int]) -> None:
        try:
            username = str(json.loads(pkt.payload.decode("utf-8"))["user"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            self._reply(addr, make_packet(MessageType.AUTH_FAIL, b"bad credentials payload"))
            return
        now = time.monotonic()
        self._challenges = {n: c for n, c in self._challenges.items() if c[1] > now}
        nonce = secrets.token_hex(16)
        self._challenges[nonce] = (username, now + CHALLENGE_TIMEOUT, None)
        payload = json.dumps({"nonce": nonce, "salt": self.users.salt(username)})
        self._reply(addr, make_packet(MessageType.CHALLENGE, payload.encode("utf-8")))

    def _handle_auth(self, pkt: Packet, addr: tuple[str, int]) -> None:
        try:
            creds = json.loads(pkt.payload.decode("utf-8"))
            username, nonce, proof = str(creds["user"]), str(creds["nonce"]), str(creds["proof"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            self._reply(addr, make_packet(MessageType.AUTH_FAIL, b"bad credentials payload"))
            return
        challenge = self._challenges.pop(nonce, None)  # each nonce is answered once
        if (challenge is None or challenge[0] != username
                or challenge[1] < time.monotonic()
                or not self.users.verify(username, nonce, proof)):
            known = ", ".join(self.users.usernames()) or "none"
            self._log(f"auth failed for user {username!r} from {addr[0]} "
                      f"(users file {self.users.path.resolve()}, known users: {known})")
            self._reply(addr, make_packet(MessageType.AUTH_FAIL, b"invalid credentials"))
            return
        session_id = challenge[2]
        if session_id is None:  # first valid answer: open a session
            now = time.monotonic()
            session_id = new_session_id()
            with self._lock:
                self._sessions = {s: v for s, v in self._sessions.items()
                                  if now - v[1] <= SESSION_TIMEOUT}
                self._sessions[session_id] = (username, now)
            self._offers = {s: o for s, o in self._offers.items() if s in self._sessions}
            self._log(f"user {username!r} authenticated from {addr[0]}:{addr[1]}")
        # keep the answered challenge: an AUTH re-sent because AUTH_OK got lost
        # gets the same session until the challenge expires
        self._challenges[nonce] = (username, challenge[1], session_id)
        self._reply(addr, make_packet(MessageType.AUTH_OK, username.encode("utf-8"),
                                       session_id=session_id))

    def _handle_list(self, pkt: Packet, addr: tuple[str, int]) -> None:
        user = self._require_session(pkt, addr)
        if user is None:
            return
        files = []
        if self.shared_dir.is_dir():
            for entry in sorted(self.shared_dir.iterdir()):
                if entry.is_file():
                    files.append({"name": entry.name, "size": entry.stat().st_size})
        payload = json.dumps(files).encode("utf-8")
        self._log(f"listed {len(files)} file(s) for {user!r}")
        self._reply(addr, make_packet(MessageType.LIST_RESP, payload,
                                       session_id=pkt.session_id))

    def _handle_offer(self, pkt: Packet, addr: tuple[str, int]) -> None:
        user = self._require_session(pkt, addr)
        if user is None:
            return
        try:
            offer = json.loads(pkt.payload.decode("utf-8"))
            offer["id"] = str(offer["id"])
            name = Path(offer["name"]).name  # strip any path components
            # "" and ".." resolve to the download dir or its parent; control and
            # bidi characters could disguise the name in the approval dialog
            if name in ("", "..") or not name.isprintable():
                raise ValueError("no usable file name")
            offer["name"] = name
            offer["size"] = int(offer["size"])
            offer["chunks"] = int(offer["chunks"])
            offer["sha256"] = str(offer["sha256"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            self._reply(addr, make_packet(MessageType.FILE_REJECT, b"bad offer",
                                          session_id=pkt.session_id))
            return
        last = self._offers.get(pkt.session_id)
        if last and last[0] == offer["id"]:
            self._reply(addr, last[1])  # a re-sent copy of an offer we already answered
            return

        accepted = False
        try:
            accepted = bool(self.approve(offer, user))
        except Exception as exc:
            self._log(f"approve callback failed: {exc}")
        if accepted:
            answer = make_packet(MessageType.FILE_ACCEPT, b"", session_id=pkt.session_id)
        else:
            answer = make_packet(MessageType.FILE_REJECT, f"rejected: {offer['name']}".encode(),
                                 session_id=pkt.session_id)
        self._offers[pkt.session_id] = (offer["id"], answer)
        self._reply(addr, answer)
        if not accepted:
            self._log(f"transfer of {offer['name']!r} from {user!r} rejected")
            return

        self._log(f"transfer of {offer['name']!r} ({offer['size']} bytes, "
                  f"{offer['chunks']} chunks) from {user!r} approved")
        dest = self.download_dir / offer["name"]  # ChunkAssembler picks a free name at the end
        assembler = ChunkAssembler(total=offer["chunks"], sha256=offer["sha256"], dest=dest)
        final = recv_chunks(self._sock, addr, assembler, pkt.session_id, timeout=DEFAULT_TIMEOUT)
        self._log(f"stored {final} ({final.stat().st_size} bytes, sha256 verified)")
        with self._lock:
            self._sessions[pkt.session_id] = (user, time.monotonic())  # a long transfer is activity

    def _reply(self, addr: tuple[str, int], pkt: Packet) -> None:
        self._sock.sendto(pkt.encode(), addr)

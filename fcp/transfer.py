"""FCP transfer engine: reliable UDP file transfer on top of the wire protocol.

The sender uses a sliding window: up to ``window_size`` chunks are in flight,
each accepted chunk is acknowledged with a CHUNK_ACK, and unacknowledged
chunks are retransmitted after a timeout.  The receiver reassembles chunks
strictly in sequence order and verifies the whole-file SHA-256 digest.
"""

from __future__ import annotations

import hashlib
import os
import socket
import tempfile
import time
from pathlib import Path

from .protocol import (
    CHUNK_SIZE,
    DEFAULT_TIMEOUT,
    DEFAULT_WINDOW_SIZE,
    MAX_RETRIES,
    MessageType,
    Packet,
    count_chunks,
    make_packet,
)


class TransferError(Exception):
    """Raised when a transfer cannot be completed."""


class SendCancelled(Exception):
    """Raised when the receiver rejects or aborts the transfer."""


def send_file(
    sock: socket.socket,
    addr: tuple[str, int],
    path: str | Path,
    session_id: int,
    chunk_size: int = CHUNK_SIZE,
    window_size: int = DEFAULT_WINDOW_SIZE,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    progress=None,
) -> None:
    """Send *path* to *addr* over the connected UDP socket *sock*.

    Each chunk is sent once and resent only when its ACK is overdue.
    *progress*, if given, is called as ``progress(acked_chunks, total_chunks)``
    each time another percent of the chunks is acknowledged.
    Returns once the receiver confirmed the file's SHA-256 (sent in the offer).
    Raises :class:`SendCancelled` if the receiver rejects the transfer and
    :class:`TransferError` if chunks cannot be delivered reliably.
    """
    path = Path(path)
    if not path.is_file():
        raise TransferError(f"not a file: {path}")
    total = count_chunks(path, chunk_size)

    base = 0                        # every chunk below base is acknowledged
    acked: set[int] = set()         # acknowledged chunks above base
    sent_at: dict[int, float] = {}  # when each chunk in the window was last sent
    retries, shown = 0, -1

    with open(path, "rb") as fh:  # read each chunk when it is sent, not all up front
        while base < total:
            now = time.monotonic()
            for seq in range(base, min(base + window_size, total)):
                # send each chunk once; resend only when its ACK is overdue
                if seq not in acked and (seq not in sent_at or now - sent_at[seq] >= timeout):
                    fh.seek(seq * chunk_size)
                    pkt = make_packet(MessageType.CHUNK, fh.read(chunk_size),
                                      session_id=session_id, seq=seq, total=total)
                    sock.sendto(pkt.encode(), addr)
                    sent_at[seq] = now

            sock.settimeout(timeout)
            try:
                data, _ = sock.recvfrom(65535)
                pkt = Packet.decode(data)
            except socket.timeout:
                retries += 1
                if retries > max_retries:
                    raise TransferError(
                        f"receiver not responding after {max_retries} retries "
                        f"({base + len(acked)}/{total} chunks acked)"
                    )
                continue
            except ValueError:
                continue  # corrupted packet, ignore and rely on retransmission

            if pkt.msg_type == MessageType.FILE_REJECT:
                raise SendCancelled(pkt.payload.decode(errors="replace"))
            if pkt.msg_type == MessageType.ERROR:
                raise TransferError(pkt.payload.decode(errors="replace"))
            if (pkt.msg_type == MessageType.CHUNK_ACK and pkt.session_id == session_id
                    and base <= pkt.seq < total and pkt.seq not in acked):
                acked.add(pkt.seq)
                retries = 0
                while base in acked:  # slide the window, forget what is behind it
                    acked.discard(base)
                    sent_at.pop(base, None)
                    base += 1
                pct = (base + len(acked)) * 100 // total
                if progress and pct != shown:  # at most ~100 calls, even for huge files
                    shown = pct
                    progress(base + len(acked), total)

    # All chunks acknowledged: announce completion and wait for the final
    # verdict.  Stale duplicate ACKs may still be queued in the socket, so
    # wait until a deadline instead of burning one retry per stale packet.
    done = make_packet(MessageType.TRANSFER_DONE, b"", session_id=session_id, total=total)
    deadline = time.monotonic() + timeout * max_retries
    while time.monotonic() < deadline:
        sock.sendto(done.encode(), addr)
        sock.settimeout(max(min(timeout, deadline - time.monotonic()), 0.05))
        try:
            data, _ = sock.recvfrom(65535)
            pkt = Packet.decode(data)
        except (socket.timeout, ValueError):
            continue
        if pkt.msg_type == MessageType.DONE_ACK:
            return
        if pkt.msg_type == MessageType.ERROR:
            raise TransferError(pkt.payload.decode(errors="replace"))
    raise TransferError("receiver did not confirm the completed transfer")


class ChunkAssembler:
    """Reassembles an incoming chunk stream in order and verifies integrity.

    Every chunk is checksummed by the packet codec before it reaches this
    class; here we validate the sequence number, buffer out-of-order chunks,
    write them in order to a temporary ``.part`` file and hash them on the way,
    so the final SHA-256 check needs no second read of the file.
    """

    def __init__(self, total: int, sha256: str, dest: str | Path):
        if total < 1:
            raise ValueError("total must be >= 1")
        self.total = total
        self.sha256 = sha256
        self.dest = Path(dest)
        self._buffer: dict[int, bytes] = {}
        self._next = 0  # next expected sequence number
        self._received = 0
        self._hash = hashlib.sha256()
        # a fresh, uniquely named .part file: never appends to a leftover one
        fd, tmp = tempfile.mkstemp(prefix=self.dest.name + ".", suffix=".part",
                                   dir=self.dest.parent)
        self._tmp = Path(tmp)
        self._fh = os.fdopen(fd, "wb")

    @property
    def received(self) -> int:
        return self._received

    @property
    def complete(self) -> bool:
        return self._next >= self.total

    def add(self, seq: int, data: bytes) -> int:
        """Add chunk *seq*. Returns the number of chunks now received."""
        if self.complete:
            return self._received
        if seq >= self.total:
            raise ValueError(f"seq {seq} out of range (total={self.total})")
        if seq not in self._buffer and seq >= self._next:
            self._buffer[seq] = data
            self._received += 1
        # Advance over consecutive buffered chunks and write them out.
        while self._next in self._buffer:
            chunk = self._buffer.pop(self._next)
            self._fh.write(chunk)
            self._hash.update(chunk)
            self._next += 1
        return self._received

    def finalize(self) -> Path:
        """Verify the SHA-256 of the reconstructed file and move it into place."""
        if not self.complete:
            raise TransferError(
                f"transfer incomplete: {self._received}/{self.total} chunks"
            )
        self._fh.close()
        actual = self._hash.hexdigest()
        if actual != self.sha256:
            self.close()
            raise TransferError(
                f"SHA-256 mismatch: expected {self.sha256}, got {actual}"
            )
        # pick the name now, not when the offer arrived: never overwrite a file
        dest, n = self.dest, 1
        while dest.exists():  # shortcut: a file created between this check and replace() is still lost
            dest = self.dest.with_name(f"{self.dest.stem} ({n}){self.dest.suffix}")
            n += 1
        self._tmp.replace(dest)
        return dest

    def close(self) -> None:
        """Close the .part file and delete it unless finalize() moved it into place."""
        self._fh.close()
        self._tmp.unlink(missing_ok=True)


def recv_chunks(
    sock: socket.socket,
    addr: tuple[str, int],
    assembler: ChunkAssembler,
    session_id: int,
    timeout: float = DEFAULT_TIMEOUT,
    idle_timeout: float = 30.0,
) -> Path:
    """Receive chunks from *addr* until the sender reports TRANSFER_DONE.

    Every accepted chunk is answered with a CHUNK_ACK.  Returns the final
    path once :meth:`ChunkAssembler.finalize` succeeds; if anything fails,
    the ``.part`` file is removed.
    """
    try:
        sock.settimeout(timeout)
        last_activity = time.monotonic()
        finished = False
        while not finished:
            try:
                data, from_addr = sock.recvfrom(65535)
            except socket.timeout:
                if time.monotonic() - last_activity > idle_timeout:
                    raise TransferError("receiver idle: sender went away")
                continue
            if from_addr[0] != addr[0]:
                continue
            try:
                pkt = Packet.decode(data)
            except ValueError:
                continue  # corrupted datagram: drop it, sender retransmits
            last_activity = time.monotonic()
            if pkt.msg_type == MessageType.CHUNK and pkt.session_id == session_id:
                try:
                    assembler.add(pkt.seq, pkt.payload)
                except ValueError:
                    continue  # out-of-range seq: protocol violation, do not ACK
                # Always ACK, even for duplicate/already-complete chunks: the
                # sender may have missed the first ACK and retransmits until it
                # sees one.  We keep answering until TRANSFER_DONE arrives.
                ack = make_packet(MessageType.CHUNK_ACK, b"", session_id=session_id,
                                  seq=pkt.seq, total=pkt.total)
                sock.sendto(ack.encode(), addr)
            elif pkt.msg_type == MessageType.TRANSFER_DONE and pkt.session_id == session_id:
                finished = True
            elif pkt.msg_type == MessageType.FILE_OFFER and pkt.session_id == session_id:
                # the sender is still offering, so our FILE_ACCEPT got lost: accept again
                sock.sendto(make_packet(MessageType.FILE_ACCEPT, b"",
                                        session_id=session_id).encode(), addr)
        try:
            result = assembler.finalize()
        except TransferError as exc:
            sock.sendto(make_packet(MessageType.ERROR, str(exc).encode(),
                                    session_id=session_id).encode(), addr)
            raise
        sock.sendto(make_packet(MessageType.DONE_ACK, b"",
                                session_id=session_id).encode(), addr)
        return result
    finally:
        assembler.close()

"""FCP wire protocol: packet codec, checksums and file chunking.

Packet layout (all integers big-endian)::

    +--------+----------+-------------+-----+-------+-------------+----------+=========+
    | magic  | msg_type | session_id  | seq | total | payload_len | checksum | payload |
    | 4 B    | 1 B      | 4 B         | 4 B | 4 B   | 4 B         | 4 B      | n B     |
    +--------+----------+-------------+-----+-------+-------------+----------+=========+

The checksum is a CRC32 over every header field except the checksum field
itself, followed by the payload.  It detects corrupted or truncated packets.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Iterator, Optional

MAGIC = b"FCP1"
PROTOCOL_VERSION = 1

# Header without the checksum field: magic, type, session, seq, total, len.
_HEADER_FMT = ">4sBIII I".replace(" ", "")
_HEADER_SIZE = struct.calcsize(_HEADER_FMT)  # 21 bytes
CHECKSUM_SIZE = 4
HEADER_SIZE = _HEADER_SIZE + CHECKSUM_SIZE  # 25 bytes

# A chunk payload must fit into a single UDP datagram together with the
# header, staying below the typical 1500 byte MTU.
CHUNK_SIZE = 1400
MAX_PAYLOAD = 65507 - HEADER_SIZE  # max UDP payload on IPv4

DEFAULT_WINDOW_SIZE = 16
DEFAULT_TIMEOUT = 0.5  # seconds
MAX_RETRIES = 10


class MessageType(IntEnum):
    AUTH = 0x01        # client -> server: username + password hash
    AUTH_OK = 0x02     # server -> client: session id granted
    AUTH_FAIL = 0x03  # server -> client: rejected
    LIST_REQ = 0x04    # client -> server: request file listing
    LIST_RESP = 0x05   # server -> client: JSON file listing
    FILE_OFFER = 0x06  # client -> server: JSON offer {name,size,sha256,chunks}
    FILE_ACCEPT = 0x07  # server -> client: transfer approved
    FILE_REJECT = 0x08  # server -> client: transfer rejected
    CHUNK = 0x10       # client -> server: raw file chunk, seq = chunk index
    CHUNK_ACK = 0x11   # server -> client: seq of the accepted chunk
    TRANSFER_DONE = 0x12  # client -> server: all chunks sent
    DONE_ACK = 0x13    # server -> client: file verified and stored
    ERROR = 0x7F       # either side: human readable error message


@dataclass
class Packet:
    msg_type: MessageType
    session_id: int = 0
    seq: int = 0
    total: int = 0
    payload: bytes = b""
    checksum: int = field(default=0, compare=False)

    def encode(self) -> bytes:
        header = struct.pack(
            _HEADER_FMT, MAGIC, int(self.msg_type), self.session_id & 0xFFFFFFFF,
            self.seq & 0xFFFFFFFF, self.total & 0xFFFFFFFF, len(self.payload),
        )
        self.checksum = zlib.crc32(header + self.payload) & 0xFFFFFFFF
        return header + struct.pack(">I", self.checksum) + self.payload

    @classmethod
    def decode(cls, data: bytes) -> "Packet":
        if len(data) < HEADER_SIZE:
            raise ValueError(f"packet too short: {len(data)} bytes")
        magic, msg_type, session_id, seq, total, payload_len = struct.unpack(
            _HEADER_FMT, data[:_HEADER_SIZE]
        )
        if magic != MAGIC:
            raise ValueError(f"bad magic: {magic!r}")
        (checksum,) = struct.unpack(">I", data[_HEADER_SIZE:HEADER_SIZE])
        payload = data[HEADER_SIZE:]
        if len(payload) != payload_len:
            raise ValueError(
                f"payload length mismatch: header says {payload_len}, got {len(payload)}"
            )
        expected = zlib.crc32(data[:_HEADER_SIZE] + payload) & 0xFFFFFFFF
        if expected != checksum:
            raise ValueError(
                f"checksum mismatch: expected {expected:#010x}, got {checksum:#010x}"
            )
        return cls(
            msg_type=MessageType(msg_type),
            session_id=session_id,
            seq=seq,
            total=total,
            payload=payload,
        )


def make_packet(msg_type: MessageType, payload: bytes = b"", session_id: int = 0,
                seq: int = 0, total: int = 0) -> Packet:
    return Packet(msg_type=msg_type, session_id=session_id, seq=seq,
                  total=total, payload=payload)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def chunk_file(path: str | Path, chunk_size: int = CHUNK_SIZE) -> Iterator[tuple[int, bytes]]:
    """Yield ``(seq, chunk)`` pairs for *path* in order, starting at seq 0."""
    if chunk_size <= 0 or chunk_size > MAX_PAYLOAD:
        raise ValueError(f"chunk_size must be in 1..{MAX_PAYLOAD}")
    with open(path, "rb") as fh:
        seq = 0
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            yield seq, chunk
            seq += 1


def count_chunks(path: str | Path, chunk_size: int = CHUNK_SIZE) -> int:
    size = Path(path).stat().st_size
    if size == 0:
        return 1  # an empty file still transfers as a single empty chunk
    return (size + chunk_size - 1) // chunk_size


def new_session_id() -> int:
    import secrets
    return secrets.randbits(32)

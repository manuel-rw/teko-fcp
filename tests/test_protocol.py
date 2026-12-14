import os
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fcp.protocol import (
    CHUNK_SIZE,
    HEADER_SIZE,
    MAGIC,
    MessageType,
    Packet,
    chunk_file,
    count_chunks,
    make_packet,
    sha256_bytes,
    sha256_file,
)


class TestPacketCodec(unittest.TestCase):
    def test_roundtrip(self):
        pkt = make_packet(MessageType.CHUNK, b"hello world", session_id=42,
                          seq=7, total=100)
        decoded = Packet.decode(pkt.encode())
        self.assertEqual(decoded.msg_type, MessageType.CHUNK)
        self.assertEqual(decoded.session_id, 42)
        self.assertEqual(decoded.seq, 7)
        self.assertEqual(decoded.total, 100)
        self.assertEqual(decoded.payload, b"hello world")

    def test_empty_payload_roundtrip(self):
        pkt = make_packet(MessageType.LIST_REQ)
        decoded = Packet.decode(pkt.encode())
        self.assertEqual(decoded.msg_type, MessageType.LIST_REQ)
        self.assertEqual(decoded.payload, b"")

    def test_max_size_payload_roundtrip(self):
        payload = os.urandom(60000)
        pkt = make_packet(MessageType.CHUNK, payload, seq=3, total=4)
        decoded = Packet.decode(pkt.encode())
        self.assertEqual(decoded.payload, payload)

    def test_corrupted_payload_detected(self):
        data = bytearray(make_packet(MessageType.CHUNK, b"abc", seq=1).encode())
        data[-1] ^= 0xFF  # flip bits in the payload
        with self.assertRaises(ValueError):
            Packet.decode(bytes(data))

    def test_corrupted_header_detected(self):
        data = bytearray(make_packet(MessageType.CHUNK, b"abc", seq=1).encode())
        data[5] ^= 0x01  # flip a bit in msg_type/session area
        with self.assertRaises(ValueError):
            Packet.decode(bytes(data))

    def test_bad_magic_rejected(self):
        data = bytearray(make_packet(MessageType.CHUNK, b"abc").encode())
        data[0:4] = b"XXXX"
        with self.assertRaises(ValueError):
            Packet.decode(bytes(data))

    def test_truncated_packet_rejected(self):
        with self.assertRaises(ValueError):
            Packet.decode(MAGIC + b"\x00" * 3)

    def test_checksum_field_matches_crc32(self):
        pkt = make_packet(MessageType.CHUNK, b"data", seq=2, total=9)
        encoded = pkt.encode()
        (stored,) = __import__("struct").unpack(">I", encoded[HEADER_SIZE - 4:HEADER_SIZE])
        expected = zlib.crc32(encoded[:HEADER_SIZE - 4] + b"data") & 0xFFFFFFFF
        self.assertEqual(stored, expected)


class TestChunking(unittest.TestCase):
    def test_chunk_file_small(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"hello")
            path = fh.name
        try:
            chunks = list(chunk_file(path, chunk_size=2))
            self.assertEqual([c for _, c in chunks], [b"he", b"ll", b"o"])
            self.assertEqual([s for s, _ in chunks], [0, 1, 2])
        finally:
            os.unlink(path)

    def test_chunk_file_empty(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            path = fh.name
        try:
            self.assertEqual(list(chunk_file(path)), [])
            self.assertEqual(count_chunks(path), 1)
        finally:
            os.unlink(path)

    def test_chunk_file_exact_multiple(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"abcd")
            path = fh.name
        try:
            chunks = list(chunk_file(path, chunk_size=2))
            self.assertEqual(len(chunks), 2)
            self.assertEqual(count_chunks(path, chunk_size=2), 2)
        finally:
            os.unlink(path)

    def test_chunk_file_large_default_size(self):
        size = CHUNK_SIZE * 3 + 17
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(os.urandom(size))
            path = fh.name
        try:
            chunks = list(chunk_file(path))
            self.assertEqual(count_chunks(path), 4)
            with open(path, "rb") as fh:
                self.assertEqual(b"".join(c for _, c in chunks), fh.read())
        finally:
            os.unlink(path)

    def test_invalid_chunk_size(self):
        with self.assertRaises(ValueError):
            list(chunk_file(__file__, chunk_size=0))


class TestHashing(unittest.TestCase):
    def test_sha256_bytes(self):
        self.assertEqual(
            sha256_bytes(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )

    def test_sha256_file_matches_bytes(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"some file content")
            path = fh.name
        try:
            self.assertEqual(sha256_file(path), sha256_bytes(b"some file content"))
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()

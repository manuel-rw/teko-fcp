import hashlib
import os
import socket
import sys
import tempfile
import threading
import tracemalloc
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fcp.protocol import CHUNK_SIZE, MessageType, Packet, make_packet, sha256_file
from fcp.transfer import ChunkAssembler, TransferError, recv_chunks, send_file


class _Wire:
    """Stands in for the sender's socket: counts CHUNK datagrams and loses
    every *lose_every*-th datagram on the way."""

    def __init__(self, sock, lose_every=0):
        self._sock, self._lose_every, self._sent, self.chunks = sock, lose_every, 0, 0

    def sendto(self, data, addr):
        self._sent += 1
        if Packet.decode(data).msg_type == MessageType.CHUNK:
            self.chunks += 1
        if self._lose_every and self._sent % self._lose_every == 0:
            return len(data)  # lost
        return self._sock.sendto(data, addr)

    def __getattr__(self, name):
        return getattr(self._sock, name)


class _AckEverything:
    """Fake socket: acknowledges every chunk and TRANSFER_DONE at once."""

    def __init__(self):
        self._replies = []

    def sendto(self, data, addr):
        pkt = Packet.decode(data)
        reply = (MessageType.CHUNK_ACK if pkt.msg_type == MessageType.CHUNK
                 else MessageType.DONE_ACK)
        self._replies.append(make_packet(reply, session_id=pkt.session_id,
                                         seq=pkt.seq).encode())
        return len(data)

    def settimeout(self, timeout):
        pass

    def recvfrom(self, size):
        return self._replies.pop(0), ("127.0.0.1", 9)


class TestChunkAssembler(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.dest = Path(self.tmpdir.name) / "out.bin"

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_in_order_reassembly(self):
        data = os.urandom(3000)
        asm = ChunkAssembler(total=3, sha256=__import__("hashlib").sha256(data).hexdigest(),
                             dest=self.dest)
        asm.add(0, data[:1000])
        asm.add(1, data[1000:2000])
        asm.add(2, data[2000:])
        self.assertTrue(asm.complete)
        asm.finalize()
        self.assertEqual(self.dest.read_bytes(), data)

    def test_out_of_order_reassembly(self):
        data = os.urandom(3000)
        import hashlib
        asm = ChunkAssembler(total=3, sha256=hashlib.sha256(data).hexdigest(), dest=self.dest)
        asm.add(2, data[2000:])
        asm.add(0, data[:1000])
        self.assertFalse(asm.complete)
        asm.add(1, data[1000:2000])
        self.assertTrue(asm.complete)
        asm.finalize()
        self.assertEqual(self.dest.read_bytes(), data)

    def test_sha_mismatch_rejected(self):
        asm = ChunkAssembler(total=1, sha256="0" * 64, dest=self.dest)
        asm.add(0, b"tampered")
        with self.assertRaises(TransferError):
            asm.finalize()
        self.assertFalse(self.dest.exists())

    def test_seq_out_of_range(self):
        asm = ChunkAssembler(total=1, sha256="0" * 64, dest=self.dest)
        with self.assertRaises(ValueError):
            asm.add(5, b"x")
        asm.close()

    def test_finalize_incomplete(self):
        asm = ChunkAssembler(total=2, sha256="0" * 64, dest=self.dest)
        asm.add(0, b"x")
        with self.assertRaises(TransferError):
            asm.finalize()
        asm.close()

    def test_leftover_part_file_is_not_reused(self):
        """Regression: chunks were appended to a .part file left by an aborted
        transfer, so the next try of the same file failed its SHA-256 check."""
        Path(str(self.dest) + ".part").write_bytes(b"left over from an aborted transfer")
        asm = ChunkAssembler(total=1, sha256=hashlib.sha256(b"fresh").hexdigest(),
                             dest=self.dest)
        asm.add(0, b"fresh")
        asm.finalize()
        self.assertEqual(self.dest.read_bytes(), b"fresh")

    def test_aborted_transfer_leaves_no_part_file(self):
        """Regression: a transfer that broke off left its .part file behind."""
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.bind(("127.0.0.1", 0))
        asm = ChunkAssembler(total=2, sha256="0" * 64, dest=self.dest)
        tx.sendto(make_packet(MessageType.CHUNK, b"half", session_id=7, seq=0,
                              total=2).encode(), rx.getsockname())
        with self.assertRaises(TransferError):  # the sender goes silent
            recv_chunks(rx, tx.getsockname(), asm, 7, timeout=0.1, idle_timeout=0.3)
        rx.close()
        tx.close()
        self.assertEqual(list(Path(self.tmpdir.name).glob("*.part")), [])


class TestLoopbackTransfer(unittest.TestCase):
    """Full send/receive over real UDP sockets on localhost."""

    def _run_transfer(self, payload: bytes, chunk_size: int = CHUNK_SIZE, lose_every: int = 0):
        """Send *payload* over UDP on localhost, losing every *lose_every*-th
        sender datagram; returns (bytes received, CHUNK datagrams sent)."""
        tmpdir = tempfile.TemporaryDirectory()
        src = Path(tmpdir.name) / "src.bin"
        dst = Path(tmpdir.name) / "dst.bin"
        src.write_bytes(payload)

        rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx_sock.bind(("127.0.0.1", 0))
        rx_port = rx_sock.getsockname()[1]
        tx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx_sock.bind(("127.0.0.1", 0))

        from fcp.protocol import count_chunks
        total = count_chunks(src, chunk_size)
        asm = ChunkAssembler(total=total, sha256=sha256_file(src), dest=dst)
        session_id = 1234

        server_result = {}

        def server():
            server_result["path"] = recv_chunks(
                rx_sock, tx_sock.getsockname(), asm, session_id, timeout=0.2,
                idle_timeout=5.0)

        t = threading.Thread(target=server)
        t.start()
        wire = _Wire(tx_sock, lose_every)
        send_file(wire, ("127.0.0.1", rx_port), src, session_id,
                  chunk_size=chunk_size, timeout=0.2)
        t.join(timeout=15)
        rx_sock.close()
        tx_sock.close()
        received = dst.read_bytes() if dst.exists() else None
        tmpdir.cleanup()
        return received, wire.chunks

    def test_small_file_single_chunk(self):
        payload = b"hello fcp"
        received, _ = self._run_transfer(payload)
        self.assertEqual(received, payload)

    def test_multi_chunk_file(self):
        payload = os.urandom(CHUNK_SIZE * 5 + 123)
        received, _ = self._run_transfer(payload)
        self.assertEqual(received, payload)

    def test_empty_file(self):
        received, _ = self._run_transfer(b"")
        self.assertEqual(received, b"")

    def test_lossy_network_without_flooding(self):
        """Lost datagrams must be resent, but chunks must not be resent on every
        reply (regression: each chunk went out ~230 times without any loss)."""
        payload = os.urandom(CHUNK_SIZE * 40)
        received, sent = self._run_transfer(payload, lose_every=7)
        self.assertEqual(received, payload)
        self.assertLess(sent, 2 * 40)

    def test_sender_streams_file_from_disk(self):
        """Regression: the sender kept every chunk of the file in memory."""
        size = 8 * 2**20
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "big.bin"
            src.write_bytes(os.urandom(size))
            tracemalloc.start()
            try:
                send_file(_AckEverything(), ("127.0.0.1", 9), src, 1)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertLess(peak, size // 2)

    def test_duplicate_chunks_still_acked_until_done(self):
        """Regression: after the assembler is complete, a retransmitted
        chunk (its ACK was lost) must still be ACKed, and DONE_ACK only
        arrives after TRANSFER_DONE."""
        import socket as sock_mod
        from fcp.protocol import MessageType, Packet, make_packet
        tmpdir = tempfile.TemporaryDirectory()
        dest = Path(tmpdir.name) / "out.bin"
        rx = sock_mod.socket(sock_mod.AF_INET, sock_mod.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        tx = sock_mod.socket(sock_mod.AF_INET, sock_mod.SOCK_DGRAM)
        tx.bind(("127.0.0.1", 0))
        tx.settimeout(2.0)
        import hashlib
        asm = ChunkAssembler(total=1, sha256=hashlib.sha256(b"data").hexdigest(), dest=dest)
        sid = 99
        result = {}

        def server():
            result["path"] = recv_chunks(rx, tx.getsockname(), asm, sid,
                                         timeout=0.2, idle_timeout=5.0)
        t = threading.Thread(target=server)
        t.start()
        chunk = make_packet(MessageType.CHUNK, b"data", session_id=sid, seq=0, total=1)
        tx.sendto(chunk.encode(), ("127.0.0.1", rx.getsockname()[1]))
        ack1 = Packet.decode(tx.recvfrom(65535)[0])
        self.assertEqual(ack1.msg_type, MessageType.CHUNK_ACK)
        # simulate lost ACK: sender retransmits the same chunk
        tx.sendto(chunk.encode(), ("127.0.0.1", rx.getsockname()[1]))
        ack2 = Packet.decode(tx.recvfrom(65535)[0])
        self.assertEqual(ack2.msg_type, MessageType.CHUNK_ACK)
        self.assertEqual(ack2.seq, 0)
        # no DONE_ACK before TRANSFER_DONE
        tx.sendto(make_packet(MessageType.TRANSFER_DONE, b"", session_id=sid).encode(),
                  ("127.0.0.1", rx.getsockname()[1]))
        done = Packet.decode(tx.recvfrom(65535)[0])
        self.assertEqual(done.msg_type, MessageType.DONE_ACK)
        t.join(timeout=5)
        self.assertEqual(dest.read_bytes(), b"data")
        rx.close(); tx.close(); tmpdir.cleanup()

    def test_missing_file_raises(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        with self.assertRaises(TransferError):
            send_file(sock, ("127.0.0.1", 9), "/nonexistent/file.bin", 1)
        sock.close()


if __name__ == "__main__":
    unittest.main()

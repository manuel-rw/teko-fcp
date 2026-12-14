import hashlib
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fcp.client import ClientError, FCPClient
from fcp.protocol import MessageType, Packet, make_packet, sha256_file
from fcp.server import FCPServer
from fcp.transfer import send_file
from fcp.users import UserStore, auth_proof, login_key


class TestUserStore(unittest.TestCase):
    def test_add_and_verify(self):
        with tempfile.TemporaryDirectory() as d:
            store = UserStore(Path(d) / "users.json")
            store.add_user("alice", "secret")

            def answer(password, nonce="n1"):
                return auth_proof(login_key(password, store.salt("alice")), nonce)

            self.assertTrue(store.verify("alice", "n1", answer("secret")))
            self.assertFalse(store.verify("alice", "n1", answer("wrong")))
            self.assertFalse(store.verify("alice", "n2", answer("secret")))  # bound to its nonce
            self.assertFalse(store.verify("bob", "n1", answer("secret")))
            # persisted across instances
            store2 = UserStore(Path(d) / "users.json")
            self.assertTrue(store2.verify("alice", "n1", answer("secret")))

    def test_existing_users_file_still_works(self):
        """users.json files written before challenge-response logins stay valid."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "users.json"
            inner = hashlib.sha256(b"secret").hexdigest()
            old_hash = hashlib.sha256(("salt" + inner).encode()).hexdigest()
            path.write_text(json.dumps({"alice": {"salt": "salt", "hash": old_hash}}))
            proof = auth_proof(login_key("secret", "salt"), "n1")
            self.assertTrue(UserStore(path).verify("alice", "n1", proof))

    def test_rejects_empty(self):
        with tempfile.TemporaryDirectory() as d:
            store = UserStore(Path(d) / "users.json")
            with self.assertRaises(ValueError):
                store.add_user("", "x")


class TestServerClientEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.shared = root / "shared"
        self.downloads = root / "Downloads"
        self.shared.mkdir()
        (self.shared / "hello.txt").write_bytes(b"hi there")
        self.users = UserStore(root / "users.json")
        self.users.add_user("demo", "demo123")
        self.offers = []
        self.server = FCPServer(
            "127.0.0.1", 0, shared_dir=self.shared, users=self.users,
            download_dir=self.downloads,
            approve=lambda offer, user: self.offers.append((offer, user)) or True,
        )
        self.server.start()
        self.port = self.server.address[1]
        self.client = FCPClient("127.0.0.1", self.port, timeout=2.0)

    def tearDown(self):
        self.client.close()
        self.server.stop()
        self.tmp.cleanup()

    def _drain_events(self):
        events = []
        while not self.server.events.empty():
            events.append(self.server.events.get())
        return events

    def test_auth_list_send(self):
        with self.assertRaises(ClientError):
            self.client.list_files()  # not authenticated yet
        user = self.client.authenticate("demo", "demo123")
        self.assertEqual(user, "demo")

        files = self.client.list_files()
        self.assertEqual(files, [{"name": "hello.txt", "size": 8}])

        payload = os.urandom(5000)
        src = Path(self.tmp.name) / "payload.bin"
        src.write_bytes(payload)
        info = self.client.send_file(src)
        self.assertEqual(info["name"], "payload.bin")
        self.assertEqual(info["chunks"], 4)

        received = self.downloads / "payload.bin"
        self.assertTrue(received.exists())
        self.assertEqual(received.read_bytes(), payload)

        self.assertEqual(len(self.offers), 1)
        offer, offer_user = self.offers[0]
        self.assertEqual(offer["name"], "payload.bin")
        self.assertEqual(offer_user, "demo")
        events = " ".join(self._drain_events())
        self.assertIn("authenticated", events)
        self.assertIn("sha256 verified", events)

    def test_stale_packets_do_not_poison_client_requests(self):
        """Leftover ERROR/garbage datagrams in the client socket buffer must
        not break the next request (regression: 'List failed: ERROR')."""
        import socket as sock_mod
        from fcp.protocol import make_packet
        self.client.authenticate("demo", "demo123")
        raw = sock_mod.socket(sock_mod.AF_INET, sock_mod.SOCK_DGRAM)
        client_port = self.client._sock.getsockname()[1]
        raw.sendto(make_packet(MessageType.ERROR, b"unexpected message type").encode(),
                   ("127.0.0.1", client_port))
        raw.sendto(b"garbage-not-a-packet", ("127.0.0.1", client_port))
        raw.close()
        files = self.client.list_files()
        self.assertEqual(files, [{"name": "hello.txt", "size": 8}])

    def test_stale_transfer_done_answered_idempotently(self):
        """A retransmitted TRANSFER_DONE must get DONE_ACK, not ERROR."""
        import socket as sock_mod
        from fcp.protocol import Packet, make_packet
        self.client.authenticate("demo", "demo123")
        raw = sock_mod.socket(sock_mod.AF_INET, sock_mod.SOCK_DGRAM)
        raw.settimeout(2.0)
        raw.bind(("127.0.0.1", 0))
        raw.sendto(make_packet(MessageType.TRANSFER_DONE,
                               session_id=self.client.session_id).encode(),
                   ("127.0.0.1", self.port))
        reply = Packet.decode(raw.recvfrom(65535)[0])
        self.assertEqual(reply.msg_type, MessageType.DONE_ACK)
        raw.close()

    def test_server_survives_client_that_left(self):
        """Regression (Windows): a reply to an already closed port made the
        next recvfrom raise ConnectionResetError, and the listener quit."""
        self.server.approve = lambda offer, user: time.sleep(0.3) or False
        self.client.authenticate("demo", "demo123")
        gone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        offer = {"id": "1", "name": "a.txt", "size": 1, "sha256": "0" * 64, "chunks": 1}
        gone.sendto(make_packet(MessageType.FILE_OFFER, json.dumps(offer).encode(),
                                session_id=self.client.session_id).encode(),
                    ("127.0.0.1", self.port))
        gone.close()  # Host A quits while Host B is still deciding
        time.sleep(0.6)
        self.assertTrue(self.server.running)
        self.assertEqual(self.client.list_files(), [{"name": "hello.txt", "size": 8}])

    def _offer_reply(self, name):
        """Offer *name* with a raw packet in the client's session; return the reply type."""
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.settimeout(2.0)
        offer = {"id": name, "name": name, "size": 1, "sha256": "0" * 64, "chunks": 1}
        raw.sendto(make_packet(MessageType.FILE_OFFER, json.dumps(offer).encode(),
                               session_id=self.client.session_id).encode(),
                   ("127.0.0.1", self.port))
        try:
            return Packet.decode(raw.recvfrom(65535)[0]).msg_type
        finally:
            raw.close()

    def test_download_never_overwrites_an_existing_file(self):
        """Regression: the free-name check ran when the offer arrived but the
        rename at the end, so a file saved in between was overwritten."""
        self.client.authenticate("demo", "demo123")
        src = Path(self.tmp.name) / "report.txt"
        src.write_bytes(os.urandom(4000))
        mine = self.downloads / "report.txt"

        def save_mine_meanwhile(done, total):
            if not mine.exists():
                mine.write_bytes(b"mine")

        self.client.send_file(src, progress=save_mine_meanwhile)
        self.assertEqual(mine.read_bytes(), b"mine")
        self.assertEqual((self.downloads / "report (1).txt").read_bytes(), src.read_bytes())

    def test_file_is_hashed_once_per_send(self):
        """The offer already carries the SHA-256; the transfer engine used to
        read and hash the whole file a second time."""
        self.client.authenticate("demo", "demo123")
        src = Path(self.tmp.name) / "once.bin"
        src.write_bytes(os.urandom(3000))
        with mock.patch("fcp.transfer.sha256_file", create=True,
                        side_effect=AssertionError("file hashed a second time")):
            info = self.client.send_file(src)
        self.assertEqual(info["sha256"], sha256_file(src))

    def test_lost_file_accept_is_sent_again(self):
        """Regression: FILE_ACCEPT went out once; if it was lost, the client kept
        offering for 5 minutes while the waiting server ignored the offers."""
        self.client.authenticate("demo", "demo123")
        reply = self.server._reply

        def lose_first_accept(addr, pkt):
            if pkt.msg_type == MessageType.FILE_ACCEPT and not hasattr(self, "lost"):
                self.lost = pkt
                return
            reply(addr, pkt)

        self.server._reply = lose_first_accept
        src = Path(self.tmp.name) / "y.bin"
        src.write_bytes(b"data")
        self.client.offer_file(src, approve_timeout=5)
        send_file(self.client._sock, ("127.0.0.1", self.port), src, self.client.session_id)
        self.assertEqual((self.downloads / "y.bin").read_bytes(), b"data")
        self.assertEqual(len(self.offers), 1)  # no second approval dialog

    def test_same_file_twice_in_one_session(self):
        """Regression: an offer with the SHA-256 of the last finished file was
        taken for a duplicate and never answered."""
        self.client.authenticate("demo", "demo123")
        src = Path(self.tmp.name) / "again.txt"
        src.write_bytes(b"same content")
        self.client.send_file(src)
        self.client.offer_file(src, approve_timeout=5)
        send_file(self.client._sock, ("127.0.0.1", self.port), src, self.client.session_id)
        self.assertEqual(len(self.offers), 2)
        self.assertEqual((self.downloads / "again (1).txt").read_bytes(), b"same content")

    def test_rejected_offer_asks_only_once(self):
        """Regression: each copy the client re-sent while the dialog was open
        brought the same dialog back after the user rejected it."""
        dialogs = []
        self.server.approve = lambda offer, user: dialogs.append(offer) or time.sleep(1.0) or False
        client = FCPClient("127.0.0.1", self.port, timeout=0.3)  # re-offers every 0.3 s
        client.authenticate("demo", "demo123")
        src = Path(self.tmp.name) / "no.txt"
        src.write_bytes(b"x")
        with self.assertRaises(ClientError):
            client.offer_file(src, approve_timeout=5)
        time.sleep(1.5)  # the queued copies reach the server meanwhile
        client.close()
        self.assertEqual(len(dialogs), 1)

    def test_offer_without_usable_file_name_rejected(self):
        self.client.authenticate("demo", "demo123")
        for name in ("", ".."):  # would resolve to the download dir or its parent
            with self.subTest(name=name):
                self.assertEqual(self._offer_reply(name), MessageType.FILE_REJECT)
        self.assertEqual(self.offers, [])

    def test_offer_with_hidden_characters_in_name_rejected(self):
        """A right-to-left mark made 'invoice<RLO>fdp.exe' show as
        'invoiceexe.pdf' in the approval dialog while saving an .exe;
        escape codes could rewrite the terminal prompt."""
        self.client.authenticate("demo", "demo123")
        for name in ("invoice‮fdp.exe", "a\x1b[2Jb.txt"):
            with self.subTest(name=name):
                self.assertEqual(self._offer_reply(name), MessageType.FILE_REJECT)
        self.assertEqual(self.offers, [])

    def test_lost_reply_is_recovered_by_resending(self):
        """Regression: login and listing sent their request once, so one lost
        packet meant 'peer did not answer in time'."""
        client = FCPClient("127.0.0.1", self.port, timeout=0.3)
        client.authenticate("demo", "demo123")
        reply = self.server._reply

        def lose_first_listing(addr, pkt):
            if pkt.msg_type == MessageType.LIST_RESP and not hasattr(self, "lost"):
                self.lost = pkt
                return
            reply(addr, pkt)

        self.server._reply = lose_first_listing
        self.assertEqual(client.list_files(), [{"name": "hello.txt", "size": 8}])
        client.close()

    @unittest.skipUnless(os.name == "nt", "only Windows reports a closed UDP port")
    def test_offer_to_stopped_server_fails_fast(self):
        self.client.authenticate("demo", "demo123")
        self.server.stop()
        src = Path(self.tmp.name) / "late.txt"
        src.write_bytes(b"x")
        start = time.monotonic()
        with self.assertRaisesRegex(ClientError, "nothing is listening"):
            self.client.offer_file(src, approve_timeout=5)
        self.assertLess(time.monotonic() - start, 2)

    def test_recorded_login_cannot_be_replayed(self):
        """Regression: the client sent sha256(password), the same on every login,
        so one recorded login packet worked like the password forever."""
        recorded = []
        dispatch = self.server._dispatch
        self.server._dispatch = lambda pkt, addr: (recorded.append(pkt.encode()),
                                                   dispatch(pkt, addr))
        with mock.patch("fcp.server.CHALLENGE_TIMEOUT", 0.2, create=True):
            self.client.authenticate("demo", "demo123")
            time.sleep(0.3)  # later, an eavesdropper replays what went over the wire
            attacker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            attacker.settimeout(1.0)
            for data in recorded:
                attacker.sendto(data, ("127.0.0.1", self.port))
            replies = []
            try:
                while True:
                    replies.append(Packet.decode(attacker.recvfrom(65535)[0]).msg_type)
            except socket.timeout:
                pass
            attacker.close()
        self.assertNotIn(MessageType.AUTH_OK, replies)

    def test_idle_session_expires(self):
        """Regression: sessions were never removed until the server restarted."""
        src = Path(self.tmp.name) / "late.txt"
        src.write_bytes(b"x")
        with mock.patch("fcp.server.SESSION_TIMEOUT", 0.3, create=True):
            self.client.authenticate("demo", "demo123")
            time.sleep(0.5)
            with self.assertRaisesRegex(ClientError, "expired"):
                self.client.list_files()
            self.client.authenticate("demo", "demo123")
            time.sleep(0.5)
            with self.assertRaisesRegex(ClientError, "expired"):
                self.client.offer_file(src, approve_timeout=3)

    def test_connected_users_lists_live_sessions_only(self):
        """The GTK users dialog calls this from its own thread."""
        with mock.patch("fcp.server.SESSION_TIMEOUT", 0.3):
            self.assertEqual(self.server.connected_users(), [])
            self.client.authenticate("demo", "demo123")
            self.assertEqual(self.server.connected_users(), ["demo"])
            time.sleep(0.5)
            self.assertEqual(self.server.connected_users(), [])  # expired

    def test_challenge_does_not_reveal_which_users_exist(self):
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.settimeout(2.0)

        def salt_for(user):
            raw.sendto(make_packet(MessageType.CHALLENGE_REQ,
                                   json.dumps({"user": user}).encode()).encode(),
                       ("127.0.0.1", self.port))
            return json.loads(Packet.decode(raw.recvfrom(65535)[0]).payload)["salt"]

        self.assertEqual(salt_for("nobody"), salt_for("nobody"))  # stable, like a real salt
        self.assertEqual(len(salt_for("nobody")), len(salt_for("demo")))
        raw.close()

    def test_user_added_elsewhere_can_log_in_without_restart(self):
        """Regression: the Qt/GTK 'Add user...' dialogs and `fcp.py --add-user`
        in another terminal write users.json through their own UserStore; the
        running server kept its stale copy and said 'invalid credentials'."""
        UserStore(self.users.path).add_user("alice", "pw")
        client = FCPClient("127.0.0.1", self.port, timeout=2.0)
        self.assertEqual(client.authenticate("alice", "pw"), "alice")
        client.close()

    def test_wrong_password_rejected(self):
        with self.assertRaises(ClientError):
            self.client.authenticate("demo", "nope")
        events = " ".join(self._drain_events())
        self.assertIn("auth failed for user 'demo'", events)
        self.assertIn("known users: demo", events)

    def test_rejecting_server(self):
        self.server.stop()
        self.server = FCPServer(
            "127.0.0.1", self.port, shared_dir=self.shared, users=self.users,
            download_dir=self.downloads, approve=lambda offer, user: False)
        self.server.start()
        self.client = FCPClient("127.0.0.1", self.server.address[1], timeout=2.0)
        self.client.authenticate("demo", "demo123")
        src = Path(self.tmp.name) / "x.bin"
        src.write_bytes(b"data")
        from fcp.client import TransferRejected  # the TUI shows this as a warning
        with self.assertRaisesRegex(TransferRejected, r"^transfer rejected: x\.bin$"):
            self.client.send_file(src)
        self.assertFalse((self.downloads / "x.bin").exists())


if __name__ == "__main__":
    unittest.main()

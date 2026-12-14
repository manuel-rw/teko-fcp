import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fcp.tui import TUI
from fcp.users import UserStore


class TestTuiInput(unittest.TestCase):
    def test_password_read_through_input_queue(self):
        """Regression: password must come from the stdin reader queue.

        getpass used to read the tty directly and raced with the reader
        thread, eating the password line (auth then failed / got stuck).
        """
        tui = TUI(users_file="unused-users.json")
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("s3cret\n")
        try:
            tui._reader.start()
            # not a tty here -> plain queue-based prompt
            self.assertEqual(tui._ask_password("password: "), "s3cret")
        finally:
            sys.stdin = old_stdin

    def test_password_hidden_on_a_terminal(self):
        """Regression: on Windows the password prompt echoed what was typed."""
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        tui = TUI(users_file="unused-users.json")
        old_stdin = sys.stdin
        sys.stdin = Terminal("typed visibly\n")
        try:
            with mock.patch("getpass.getpass", return_value="s3cret") as hidden:
                tui._reader.start()
                self.assertEqual(tui._ask_password("password: "), "s3cret")
            hidden.assert_called_once()
        finally:
            sys.stdin = old_stdin

    def test_approval_prompt_while_waiting_for_input(self):
        """The approval prompt takes one line, the menu prompt gets the next."""
        tui = TUI(users_file="unused-users.json")
        done, answer = threading.Event(), {}
        tui.bridge.pending.put(({"name": "a.txt", "size": 1, "chunks": 1}, "demo", done, answer))
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("y\n4\n")
        try:
            tui._reader.start()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(tui._ask("choose> "), "4")
        finally:
            sys.stdin = old_stdin
        self.assertTrue(done.is_set() and answer["accept"])

    def test_ask_reads_lines_in_order(self):
        tui = TUI(users_file="unused-users.json")
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("first\nsecond\n")
        try:
            tui._reader.start()
            self.assertEqual(tui._ask("a: "), "first")
            self.assertEqual(tui._ask("b: "), "second")
        finally:
            sys.stdin = old_stdin

    def test_bad_port_is_reported_not_fatal(self):
        """Regression: a typo like '50o0' raised out of run() and ended the app,
        including a server running in it."""
        tui = TUI(users_file="unused-users.json")
        out = io.StringIO()
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("2\n192.168.1.5:50o0\n6\n")  # connect, typo, quit
        try:
            with contextlib.redirect_stdout(out):
                tui.run()
        finally:
            sys.stdin = old_stdin
        self.assertIn("50o0", out.getvalue())

    def test_server_log_still_shown_after_restart(self):
        """Regression: 'stop server' set the printer's stop flag for good, so
        after a restart no server messages (e.g. failed logins) appeared."""
        with tempfile.TemporaryDirectory() as d:
            users = Path(d) / "users.json"
            UserStore(users).add_user("demo", "demo123")
            tui = TUI(users_file=str(users), shared_dir=str(Path(d) / "shared"),
                      download_dir=Path(d) / "dl")
            old_stdin = sys.stdin
            sys.stdin = io.StringIO("0\n\n0\n\n")  # any free port, default shared dir; twice
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    tui._reader.start()
                    tui.start_server()
                    tui.stop_server()
                    tui.start_server()
                    time.sleep(0.3)
                    alive = tui._printer.is_alive()
                    tui.stop_server()
            finally:
                sys.stdin = old_stdin
        self.assertTrue(alive)


if __name__ == "__main__":
    unittest.main()

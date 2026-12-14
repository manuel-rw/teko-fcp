import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fcp.tui import TUI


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


if __name__ == "__main__":
    unittest.main()

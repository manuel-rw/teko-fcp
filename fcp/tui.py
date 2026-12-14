"""FCP terminal UI (TUI).

One single TUI is used on both roles: Client uses it to connect, authenticate,
list remote files and send files; Server uses the very same TUI to run the
server and approve incoming transfers in a dialog.  Pure stdlib, works on
Windows and Linux.

A background thread reads stdin (one line per request, getpass for
passwords) so the main loop can answer server approval dialogs even while it
is waiting for input.
"""

from __future__ import annotations

import getpass
import os
import queue
import sys
import threading
from pathlib import Path

from .client import ClientError, FCPClient
from .server import FCPServer
from .transfer import SendCancelled, TransferError
from .users import UserStore

DEFAULT_PORT = 5000

_COLORS = {
    "reset": "\033[0m", "bold": "\033[1m", "red": "\033[31m",
    "green": "\033[32m", "yellow": "\033[33m", "cyan": "\033[36m",
}
_USE_COLOR = os.environ.get("NO_COLOR") is None and sys.stdout.isatty()


def _paint(text: str, *styles: str) -> str:
    if not _USE_COLOR:
        return text
    prefix = "".join(_COLORS.get(s, "") for s in styles)
    return f"{prefix}{text}{_COLORS['reset']}" if prefix else text


def clear() -> None:
    if os.name == "nt":
        os.system("cls")
    else:
        os.system("clear")


def info(msg: str) -> None:
    print(_paint(msg, "cyan"), flush=True)


def ok(msg: str) -> None:
    print(_paint(msg, "green"), flush=True)


def warn(msg: str) -> None:
    print(_paint(msg, "yellow"), flush=True)


def err(msg: str) -> None:
    print(_paint(msg, "red"), flush=True)


class _InputReader(threading.Thread):
    """Reads one stdin line per request into a queue, so the main loop never
    blocks on input and only this thread ever reads the keyboard."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.requests: "queue.Queue[bool]" = queue.Queue()  # True: hide what is typed
        self.lines: "queue.Queue[str]" = queue.Queue()

    def run(self) -> None:
        while True:
            hide = self.requests.get()
            try:
                if hide and sys.stdin.isatty():
                    line = getpass.getpass("")  # no echo, on Windows too
                else:
                    line = sys.stdin.readline()
                    if not line:
                        return  # stdin closed
            except (EOFError, ValueError):
                return  # stdin closed
            self.lines.put(line)


class ApprovalBridge:
    """Connects the server library's blocking approve callback to the TUI.

    The server listener thread calls :meth:`callback`; the TUI main thread
    picks the request up from :attr:`pending` and answers through the event.
    """

    def __init__(self) -> None:
        self.pending: "queue.Queue[tuple[dict, str, threading.Event, dict]]" = queue.Queue()

    def callback(self, offer: dict, user: str) -> bool:
        done: threading.Event = threading.Event()
        answer: dict = {}
        self.pending.put((offer, user, done, answer))
        done.wait()
        return bool(answer.get("accept"))


class TUI:
    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                 shared_dir: str = "shared", users_file: str = "users.json",
                 download_dir: Path | None = None):
        self.default_host = host
        self.default_port = port
        self.shared_dir = shared_dir
        self.users_file = users_file
        self.download_dir = download_dir or (Path.home() / "Downloads")
        self.server: FCPServer | None = None
        self.bridge = ApprovalBridge()
        self.client: FCPClient | None = None
        self._reader = _InputReader()
        self._line_requested = False
        self._stop_printer = threading.Event()
        self._printer: threading.Thread | None = None

    # ------------------------------------------------------------- input io
    def _read_line(self, hide: bool = False) -> str:
        """Wait for one input line, servicing approval dialogs meanwhile."""
        while True:
            if not self._line_requested:  # an approval prompt may have used the last one
                self._reader.requests.put(hide)
                self._line_requested = True
            self._handle_approvals()
            try:
                line = self._reader.lines.get(timeout=0.2)
            except queue.Empty:
                continue
            self._line_requested = False
            return line.rstrip("\n")

    def _ask(self, prompt: str) -> str:
        """Print *prompt* and wait for one input line, servicing approvals."""
        print(_paint(prompt, "bold"), end="", flush=True)
        return self._read_line()

    def _ask_password(self, prompt: str) -> str:
        """Password prompt without echo: the reader thread uses getpass on a
        terminal (it is the only thread reading stdin, so nothing races it)."""
        print(_paint(prompt, "bold"), end="", flush=True)
        return self._read_line(hide=True)

    # ------------------------------------------------------------------ loop
    def run(self) -> None:
        self._reader.start()
        info("FCP - File Copy Protocol (UDP)")
        while True:
            self._handle_approvals()
            choice = self._menu()
            try:
                if choice == "1":
                    self.start_server()
                elif choice == "2":
                    self.connect()
                elif choice == "3":
                    self.list_remote_files()
                elif choice == "4":
                    self.send_file()
                elif choice == "5":
                    self.stop_server()
                elif choice == "6":
                    self.quit()
                    return
            except Exception as exc:  # bad input, port in use...: report it, keep the server running
                err(f"error: {exc}")

    def _menu(self) -> str:
        server_running = bool(self.server and self.server.running)
        if server_running:
            server_state = _paint(f"ON :{self.server.address[1]}", "green")
        else:
            server_state = _paint("OFF", "red")
        if self.client and self.client.session_id:
            client_state = _paint(
                f"connected to {self.client.host}:{self.client.port} as {self.client.username}",
                "green")
        else:
            client_state = _paint("not connected", "red")
        print()
        print(f"  server (Server) {server_state}   client (Client) {client_state}")
        print("  1) start server (share files, receive transfers)")
        print("  2) connect to a host and authenticate")
        print("  3) list files on the connected host")
        print("  4) send a file to the connected host")
        print("  5) stop server")
        print("  6) quit")
        return self._ask("choose> ").strip()

    # --------------------------------------------------------------- server
    def start_server(self) -> None:
        if self.server and self.server.running:
            warn("server already running")
            return
        port = self._ask(f"port [{self.default_port}]: ").strip()
        port = int(port) if port else self.default_port
        shared = self._ask(f"shared directory [{self.shared_dir}]: ").strip() or self.shared_dir
        users = UserStore(self.users_file)
        if not users.usernames():
            warn(f"no users in {Path(self.users_file).resolve()} yet - add one now")
            self._add_user(users)
        else:
            info(f"users file: {Path(self.users_file).resolve()} "
                 f"(known users: {', '.join(users.usernames())})")
        self.server = FCPServer("0.0.0.0", port, shared_dir=shared, users=users,
                               download_dir=self.download_dir,
                               approve=self.bridge.callback)
        self.server.start()
        self._stop_printer.clear()  # a previous "stop server" set it
        self._printer = threading.Thread(target=self._event_printer, daemon=True)
        self._printer.start()
        ok(f"server listening on port {self.server.address[1]}, "
           f"sharing {Path(shared).resolve()}, downloads -> {self.download_dir}")

    def stop_server(self) -> None:
        if self.server:
            self.server.stop()
            self.server = None
            self._stop_printer.set()
            ok("server stopped")
        else:
            warn("server is not running")

    def _add_user(self, users: UserStore) -> None:
        name = self._ask("new username: ").strip()
        pw = self._ask_password("new password: ")
        try:
            users.add_user(name, pw)
            ok(f"user {name!r} added to {self.users_file}")
        except ValueError as exc:
            err(str(exc))

    def _event_printer(self) -> None:
        while not self._stop_printer.is_set():
            if self.server is None:
                return
            try:
                msg = self.server.events.get(timeout=0.2)
            except queue.Empty:
                continue
            info(f"[server] {msg}")

    def _handle_approvals(self) -> None:
        while True:
            try:
                offer, user, done, answer = self.bridge.pending.get_nowait()
            except queue.Empty:
                return
            print()
            warn(f"incoming transfer from {user!r}: {offer['name']} "
                 f"({offer['size']} bytes, {offer['chunks']} chunks)")
            reply = self._ask("approve this transfer? [y/N]: ").strip().lower()
            answer["accept"] = reply in ("y", "yes")
            done.set()
            ok("accepted" if answer["accept"] else "rejected")

    # --------------------------------------------------------------- client
    def connect(self) -> None:
        if self.client and self.client.session_id:
            warn("already connected - restart the app to connect elsewhere")
            return
        target = self._ask(f"host:port [{self.default_host}:{self.default_port}]: ").strip()
        if not target:
            target = f"{self.default_host}:{self.default_port}"
        if ":" in target:
            host, _, port = target.rpartition(":")
            port = int(port)
        else:
            host, port = target, self.default_port
        username = self._ask("username: ").strip()
        password = self._ask_password("password: ")
        self.client = FCPClient(host, port)
        try:
            name = self.client.authenticate(username, password)
            ok(f"authenticated as {name!r} on {host}:{port}")
        except ClientError as exc:
            err(f"connect failed: {exc} (check username/password against the "
                f"server's users file)")
            self.client.close()
            self.client = None
        except OSError as exc:
            err(f"connect failed: {exc}")
            self.client.close()
            self.client = None

    def list_remote_files(self) -> None:
        if not self._require_client():
            return
        try:
            files = self.client.list_files()
        except (ClientError, OSError) as exc:
            err(f"list failed: {exc}")
            return
        if not files:
            info("the remote host shares no files")
            return
        print(f"{'name':<40} {'size':>12}", flush=True)
        for f in files:
            print(f"{f['name']:<40} {f['size']:>12}", flush=True)

    def send_file(self) -> None:
        if not self._require_client():
            return
        path = Path(self._ask("file location: ").strip().strip('"')).expanduser()
        if not path.is_file():
            err(f"not a file: {path}")
            return
        # Run the transfer in a worker thread: while it waits for the
        # receiver's FILE_ACCEPT, the main thread stays free to answer the
        # approval dialog of the server side of this same TUI.
        outcome: dict = {}

        def work() -> None:
            def progress(done: int, total: int) -> None:
                pct = 100.0 * done / total if total else 100.0
                print(f"\rsending {path.name}: {done}/{total} chunks ({pct:.0f}%)   ",
                      end="", flush=True)
            try:
                outcome["result"] = self.client.send_file(path, progress=progress)
            except Exception as exc:  # reported by the main thread below
                outcome["error"] = exc

        worker = threading.Thread(target=work, daemon=True)
        info(f"sending {path} to {self.client.host}:{self.client.port} ...")
        worker.start()
        while worker.is_alive():
            self._handle_approvals()
            worker.join(timeout=0.1)
        print()
        if "result" in outcome:
            r = outcome["result"]
            ok(f"sent {r['name']} ({r['size']} bytes, {r['chunks']} chunks, "
               f"sha256 {r['sha256'][:16]}...) - verified by receiver")
        elif isinstance(outcome.get("error"), SendCancelled):
            warn(f"receiver rejected the transfer: {outcome['error']}")
        else:
            err(f"transfer failed: {outcome.get('error')}")

    def _require_client(self) -> bool:
        if self.client and self.client.session_id:
            return True
        warn("connect to a host first (option 2)")
        return False

    def quit(self) -> None:
        self.stop_server()
        if self.client:
            self.client.close()
        info("bye")

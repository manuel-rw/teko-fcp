#!/usr/bin/env python3
"""FCP - File Copy Protocol: single TUI entry point for Client and Server.

Usage:
    python fcp.py                     # start the TUI
    python fcp.py --port 6000         # default port for server/client prompts
    python fcp.py --add-user demo:demo123   # add a user to users.json and exit

Server (receiver):  start the server (menu option 1) and approve incoming
                     transfers in the dialog. Files land in ~/Downloads.
Client (sender):    connect + authenticate (option 2), list remote files
                   (option 3), send a file (option 4).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fcp.tui import DEFAULT_PORT, TUI
from fcp.users import UserStore


def main() -> int:
    parser = argparse.ArgumentParser(description="FCP - File Copy Protocol (UDP)")
    parser.add_argument("--host", default="127.0.0.1", help="default peer host")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="default port")
    parser.add_argument("--shared-dir", default="shared", help="directory shared by the server")
    parser.add_argument("--users", default="users.json", help="user database file")
    parser.add_argument("--download-dir", default=None,
                        help="where received files are stored (default: ~/Downloads)")
    parser.add_argument("--add-user", metavar="NAME:PASSWORD",
                        help="add a user to the user database and exit")
    args = parser.parse_args()

    if args.add_user:
        name, sep, password = args.add_user.partition(":")
        name, password = name.strip(), password.strip()
        if not sep or not name or not password:
            print("error: --add-user expects NAME:PASSWORD", file=sys.stderr)
            return 2
        store = UserStore(args.users)
        store.add_user(name, password)
        print(f"user {name!r} added to {Path(args.users).resolve()}")
        return 0

    download_dir = Path(args.download_dir).expanduser() if args.download_dir else None
    tui = TUI(host=args.host, port=args.port, shared_dir=args.shared_dir,
              users_file=args.users, download_dir=download_dir)
    try:
        tui.run()
    except (KeyboardInterrupt, EOFError):
        print()
        tui.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())

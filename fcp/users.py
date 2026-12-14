"""FCP user store: salted password hashes in a JSON file.

Passwords are never stored in plain text.  For each user we store a random
salt and ``sha256(salt + sha256(password))``.  The client sends only
``sha256(password)``; the server combines it with the salt and compares.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from pathlib import Path


def hash_password(password: str) -> str:
    """Client-side hash of the password (sent over the wire)."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _server_hash(password_hash: str, salt: str) -> str:
    return hashlib.sha256((salt + password_hash).encode("utf-8")).hexdigest()


class UserStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._users: dict[str, dict[str, str]] = {}
        if self.path.exists():
            self._users = json.loads(self.path.read_text(encoding="utf-8"))

    def add_user(self, username: str, password: str) -> None:
        if not username or not password:
            raise ValueError("username and password must be non-empty")
        salt = secrets.token_hex(16)
        self._users[username] = {
            "salt": salt,
            "hash": _server_hash(hash_password(password), salt),
        }
        self._save()

    def verify(self, username: str, password_hash: str) -> bool:
        entry = self._users.get(username)
        if not entry:
            return False
        return secrets.compare_digest(entry["hash"], _server_hash(password_hash, entry["salt"]))

    def usernames(self) -> list[str]:
        return sorted(self._users)

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._users, indent=2), encoding="utf-8")

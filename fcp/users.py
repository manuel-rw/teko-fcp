"""FCP user store: salted password hashes in a JSON file.

Passwords are never stored or sent.  For each user we store a random salt
and the login key ``sha256(salt + sha256(password))``.  To log in, the
server sends the salt and a one-time nonce; the client derives the login key
from the password and answers ``HMAC(login key, nonce)``, so a recorded login
cannot be replayed.  The stored key itself works for FCP logins, so keep
users.json private.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from pathlib import Path


def login_key(password: str, salt: str) -> str:
    """sha256(salt + sha256(password)): stored per user, and derived by the
    client from the password and the salt sent in the login challenge."""
    inner = hashlib.sha256(password.encode("utf-8")).hexdigest()
    return hashlib.sha256((salt + inner).encode("utf-8")).hexdigest()


def auth_proof(key: str, nonce: str) -> str:
    """The answer to a login challenge; valid for this one nonce only."""
    return hmac.new(key.encode("utf-8"), nonce.encode("utf-8"), hashlib.sha256).hexdigest()


class UserStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._users: dict[str, dict[str, str]] = {}
        self._seen: tuple[int, int] | None = None  # (mtime_ns, size) when last read
        self._fake_key = secrets.token_bytes(16)
        self._reload()

    def _reload(self) -> None:
        """Re-read the file if another UserStore or process changed it, e.g. a
        GUI 'Add user...' dialog or `fcp.py --add-user` while a server runs."""
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return
        if (st.st_mtime_ns, st.st_size) != self._seen:
            self._users = json.loads(self.path.read_text(encoding="utf-8"))
            self._seen = (st.st_mtime_ns, st.st_size)

    def add_user(self, username: str, password: str) -> None:
        if not username or not password:
            raise ValueError("username and password must be non-empty")
        self._reload()  # don't save over users someone else just added
        salt = secrets.token_hex(16)
        self._users[username] = {"salt": salt, "hash": login_key(password, salt)}
        self._save()

    def salt(self, username: str) -> str:
        """The user's salt. Unknown users get a stable fake one, so a login
        challenge does not reveal which usernames exist."""
        self._reload()
        entry = self._users.get(username)
        if entry:
            return entry["salt"]
        return hmac.new(self._fake_key, username.encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    def verify(self, username: str, nonce: str, proof: str) -> bool:
        self._reload()
        entry = self._users.get(username)
        return bool(entry) and hmac.compare_digest(
            auth_proof(entry["hash"], nonce).encode(), proof.encode("utf-8"))

    def usernames(self) -> list[str]:
        self._reload()
        return sorted(self._users)

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._users, indent=2), encoding="utf-8")

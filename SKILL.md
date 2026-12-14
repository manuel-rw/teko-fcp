# SKILL: FCP — File Copy Protocol (teko-fcp)

Use this skill when working on this repository: implementing or changing the FCP
protocol, the transfer engine, the server/client libraries, the TUI, or the docs.

## What FCP is

A proprietary UDP-based P2P protocol (pure Python stdlib, Windows + Linux) that
copies files from Client to Server. Files are chunked (1400 B), each chunk carries
a CRC32 checksum and a sequence number, the receiver ACKs every chunk and the sender
retransmits on timeout (sliding window of 16), and the reassembled file is verified
with SHA-256 on both sides. Both hosts run the same TUI (`python fcp.py`); Server
approves incoming transfers in a dialog, files land in `~/Downloads`.

## Key invariants (do not break)

1. Packet format in `fcp/protocol.py`: magic `FCP1`, big-endian header
   (type, session_id, seq, total, payload_len), CRC32 over header+payload, then
   payload. `Packet.decode` must reject bad magic, length mismatches and checksum
   mismatches.
2. `fcp/server.py` is a **library**: no `input()`/`print()` UI inside; the transfer
   approval is the injected blocking `approve(offer, user) -> bool` callback; log
   events go to `server.events` (a `queue.Queue`).
3. The CLI (`fcp/tui.py`, `fcp.py`) is the only UI. The approval dialog must stay
   responsive while a transfer runs — that is why stdin is read by a background
   thread and why `FCPClient.offer_file` waits (with resends) for the verdict.
4. Received files default to `Path.home() / "Downloads"`; chunk reassembly writes a
   `.part` file and only renames after the SHA-256 matches.
5. Semantic commits, one per chunk, push after every commit. Stdlib only.

## Workflow

1. Read `AGENTS.md` and `README.md` first; check `git status`/`git log`.
2. Make the smallest change in the right layer (protocol → transfer → server/
   client → tui → docs).
3. Add tests in `tests/`; run `python -m unittest discover -s tests`.
4. Commit with a semantic message and push.

## Quick commands

```bash
python fcp.py --add-user demo:demo123   # create account
python fcp.py                            # TUI (both roles use this)
python -m unittest discover -s tests -v  # test suite
```

## Mermaid: message flow

```mermaid
sequenceDiagram
    A->>B: CHALLENGE_REQ user
    B->>A: CHALLENGE one-time nonce + salt
    A->>B: AUTH user + nonce + HMAC(sha256(salt + sha256(password)), nonce)
    B->>A: AUTH_OK session_id (expires after 30 min idle)
    A->>B: LIST_REQ / FILE_OFFER {id,name,size,sha256,chunks}
    Note over B: approval dialog
    B->>A: FILE_ACCEPT, then CHUNK_ACK per CHUNK (seq ordered)
    A->>B: TRANSFER_DONE
    B->>A: DONE_ACK after SHA-256 verify -> ~/Downloads
```

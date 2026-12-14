"""FCP - File Copy Protocol.

A proprietary UDP-based P2P protocol for copying files from host A to host B.
Files are chunked, each chunk carries a CRC32 checksum, chunks are ordered
by sequence number and ACKed by the receiver, and the whole file is validated
with a SHA-256 digest on both sides.
"""

__version__ = "0.1.0"

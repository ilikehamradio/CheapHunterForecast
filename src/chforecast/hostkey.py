"""Read an SSH server's host key, so the user can confirm its fingerprint before the server trusts it (SFTP sources).

Only the start of an SSH connection is made: version strings, the key-exchange offer, and one key-exchange message.
The server answers it with its host key, and we hang up there. Nothing is logged in to, no password or key is sent,
and no crypto library is needed: the key-exchange value we send is a valid public value (random bytes for
curve25519, the curve's generator point for nistp256, 2 for Diffie-Hellman), and we never use the result.
"""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import struct

KEX = ("curve25519-sha256", "curve25519-sha256@libssh.org", "ecdh-sha2-nistp256",
       "diffie-hellman-group14-sha256", "diffie-hellman-group16-sha512", "diffie-hellman-group14-sha1")
# the first one the server also has is the one it presents, so ask for the strongest kinds first
HOST_KEY_ALGS = ("ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
                 "rsa-sha2-512", "rsa-sha2-256", "ssh-rsa")
CIPHERS = ("chacha20-poly1305@openssh.com", "aes128-gcm@openssh.com", "aes256-gcm@openssh.com", "aes128-ctr",
           "aes192-ctr", "aes256-ctr")
MACS = ("hmac-sha2-256-etm@openssh.com", "hmac-sha2-512-etm@openssh.com", "hmac-sha2-256", "hmac-sha2-512",
        "hmac-sha1")
# P-256 generator, uncompressed (SEC 1): a valid point to send for ecdh-sha2-nistp256
P256_G = bytes.fromhex("04" "6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296"
                       "4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5")


class HostKeyError(Exception):
    pass


def _s(b: bytes) -> bytes:
    return struct.pack(">I", len(b)) + b


def _names(xs) -> bytes:
    return _s(",".join(xs).encode())


class _Conn:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise HostKeyError("the server closed the connection during the SSH handshake")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def line(self) -> bytes:
        while b"\n" not in self.buf:
            if len(self.buf) > 8192:
                raise HostKeyError("that isn't an SSH server")
            chunk = self.sock.recv(4096)
            if not chunk:
                raise HostKeyError("the server closed the connection: is this the SSH/SFTP port?")
            self.buf += chunk
        ln, _, self.buf = self.buf.partition(b"\n")
        return ln.rstrip(b"\r")

    def packet(self) -> bytes:
        length = struct.unpack(">I", self._read(4))[0]
        if not 5 <= length <= 256 * 1024:
            raise HostKeyError("unexpected answer from the SSH server")
        body = self._read(length)
        pad = body[0]
        return body[1:length - pad]

    def send(self, payload: bytes):
        pad = 8 - (len(payload) + 5) % 8
        if pad < 4:
            pad += 8
        self.sock.sendall(struct.pack(">IB", len(payload) + pad + 1, pad) + payload + os.urandom(pad))


def _parse_names(p: bytes, off: int) -> tuple[list[str], int]:
    n = struct.unpack(">I", p[off:off + 4])[0]
    return p[off + 4:off + 4 + n].decode(errors="replace").split(","), off + 4 + n


def scan(host: str, port: int = 22, timeout: float = 10) -> dict:
    """The server's host key: {"algorithm", "key_type", "blob" (base64), "fingerprint" (SHA256:...),
    "addresses" (the IPs the name resolved to)}."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise HostKeyError(f"can't find the address of {host}")
    addresses = list(dict.fromkeys(i[4][0] for i in infos))
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        raise HostKeyError(f"can't connect to {host} port {port}: {e.strerror or e}")
    with sock:
        c = _Conn(sock)
        try:
            sock.sendall(b"SSH-2.0-chforecast_hostkey\r\n")
            for _ in range(50):                     # servers may send other lines before their version
                ln = c.line()
                if ln.startswith(b"SSH-"):
                    break
            else:
                raise HostKeyError("that isn't an SSH server")
            if not ln.startswith((b"SSH-2.0-", b"SSH-1.99-")):
                raise HostKeyError("the server only speaks an old SSH version")
            c.send(bytes([20]) + os.urandom(16) + _names(KEX) + _names(HOST_KEY_ALGS) + _names(CIPHERS) * 2
                   + _names(MACS) * 2 + _names(["none"]) * 2 + _names([]) * 2 + b"\0" + b"\0\0\0\0")
            for _ in range(20):
                p = c.packet()
                if p[:1] == b"\x14":
                    break
            else:
                raise HostKeyError("the server didn't start the key exchange")
            kex, off = _parse_names(p, 17)
            algs, _ = _parse_names(p, off)
            kx = next((k for k in KEX if k in kex), None)
            alg = next((a for a in HOST_KEY_ALGS if a in algs), None)
            if kx is None or alg is None:
                raise HostKeyError("the server offers no key exchange or host key type this check knows")
            if kx.startswith("curve25519"):
                value = _s(os.urandom(32))
            elif kx.startswith("ecdh"):
                value = _s(P256_G)
            else:
                value = _s(b"\x02")                 # mpint 2
            c.send(bytes([30]) + value)
            for _ in range(20):
                p = c.packet()
                if p[:1] == b"\x1f":
                    break
                if p[:1] == b"\x01":
                    raise HostKeyError("the server ended the handshake")
            else:
                raise HostKeyError("the server didn't send its host key")
        except (OSError, struct.error, IndexError) as e:
            raise HostKeyError(f"SSH handshake with {host} failed: {e}")
    n = struct.unpack(">I", p[1:5])[0]
    blob = p[5:5 + n]
    key_type = blob[4:4 + struct.unpack(">I", blob[:4])[0]].decode(errors="replace")
    return {"algorithm": alg, "key_type": key_type, "blob": base64.b64encode(blob).decode(),
            "fingerprint": fingerprint(blob), "addresses": addresses}


def fingerprint(blob: bytes) -> str:
    """As ssh-keygen -l shows it."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def known_hosts_line(host: str, port: int, key: dict) -> str:
    """One known_hosts line for the name and every address it resolved to: Go's SSH client (rclone) checks both."""
    def fmt(h):
        return h if port == 22 else f"[{h}]:{port}"
    names = list(dict.fromkeys([host, *key.get("addresses", [])]))
    return ",".join(fmt(h) for h in names) + f" {key['key_type']} {key['blob']}\n"

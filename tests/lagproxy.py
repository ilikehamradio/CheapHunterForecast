"""A TCP proxy on 127.0.0.1 that holds every new connection for `delay` seconds before passing it on, like a slow
SSH handshake on an old NAS, and counts the connections it accepted (one SFTP login each), how many are open now
(`active`: SSH sessions on the NAS) and the most that were open at once (`peak`)."""
from __future__ import annotations

import socket
import threading
import time


class LagProxy:
    def __init__(self, upstream_port: int, delay: float = 1.0):
        self.upstream, self.delay = upstream_port, delay
        self.connections = 0
        self.active = 0
        self.peak = 0
        self._lock = threading.Lock()
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(64)
        self.port = self._sock.getsockname()[1]
        self._open: list[socket.socket] = []
        self._stop = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                c, _ = self._sock.accept()
            except OSError:
                return
            with self._lock:
                self.connections += 1
                self.active += 1
                self.peak = max(self.peak, self.active)
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _handle(self, c):
        time.sleep(self.delay)
        try:
            u = socket.create_connection(("127.0.0.1", self.upstream))
        except OSError:
            c.close()
            self._ended()
            return
        self._open += [c, u]
        done = []
        for a, b in ((c, u), (u, c)):
            threading.Thread(target=self._pipe, args=(a, b, done), daemon=True).start()

    def _ended(self):
        with self._lock:
            self.active -= 1

    def _pipe(self, a, b, done):
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        finally:
            for s in (a, b):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            with self._lock:
                done.append(1)
                last = len(done) == 2
            if last:
                self._ended()

    def close(self):
        self._stop = True
        self._sock.close()
        for s in self._open:
            try:
                s.close()
            except OSError:
                pass

"""Cihaza etkileşimli terminal: tarayıcı (xterm.js) ⇄ WebSocket ⇄ PTY ⇄ `docker exec -it <cihaz> <kabuk>`.

Gerçek bir SSH oturumu gibidir: cd, Tab tamamlama, vtysh içinde '?' yardımı, tcpdump'ın canlı akması, Ctrl+C.
Harici kütüphane yok; WebSocket (RFC 6455) çerçeveleri burada çözülür. Güvenlik sınırı:
  - konsol yalnız 127.0.0.1'de dinler (SSH tüneliyle açılır)
  - Origin başlığı konsolun kendi adresi olmalı (başka bir sitenin tarayıcıdan bağlanmasını engeller)
  - cihaz adı intent'teki düğümlerden biri olmalı; oturum açılışı ve kapanışı state/audit/operator.jsonl'e yazılır
Lab kilidi burada uygulanmaz: operatör her zaman cihaza girebilir; deney sürüyorsa açılışta uyarı basılır.
"""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import pty
import select
import signal
import struct
import subprocess
import termios
import time
from urllib.parse import parse_qs, urlparse

from ..intent import Intent
from .lab_console import _audit, lab_busy

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
# bash varsa bash (geçmiş, Tab tamamlama), yoksa ash; ikisi de oturum kabuğu olarak
SHELL = "export TERM=xterm-256color; command -v bash >/dev/null && exec bash -l || exec sh -l"


def _frame(payload: bytes, opcode: int = 2) -> bytes:
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack("!H", n)
    else:
        head += bytes([127]) + struct.pack("!Q", n)
    return head + payload


class _Reader:
    """İstemciden gelen (maskeli) WebSocket çerçevelerini okur."""

    def __init__(self, sock):
        self.sock, self.buf = sock, b""

    def _need(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("istemci kapattı")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def read(self) -> tuple[int, bytes]:
        b1, b2 = self._need(2)
        opcode, n = b1 & 0x0F, b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", self._need(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self._need(8))[0]
        mask = self._need(4) if b2 & 0x80 else b"\0\0\0\0"
        data = bytearray(self._need(n))
        for i in range(n):
            data[i] ^= mask[i % 4]
        return opcode, bytes(data)


def serve(handler, settings) -> None:
    """GET /lab/pty?device=<ad> isteğini WebSocket'e yükseltir ve cihaz kabuğuna bağlar."""
    q = parse_qs(urlparse(handler.path).query)
    device = (q.get("device") or [""])[0]
    origin = handler.headers.get("Origin", "")
    host = handler.headers.get("Host", "")
    if urlparse(origin).netloc != host or urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
        handler.send_error(403, "Origin reddedildi")
        return
    intent = Intent.load(settings.intent_file)
    if device not in intent.nodes:
        handler.send_error(400, "bilinmeyen cihaz")
        return
    key = handler.headers.get("Sec-WebSocket-Key")
    if handler.headers.get("Upgrade", "").lower() != "websocket" or not key:
        handler.send_error(400, "WebSocket bekleniyor")
        return
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    handler.send_response(101, "Switching Protocols")
    handler.send_header("Upgrade", "websocket")
    handler.send_header("Connection", "Upgrade")
    handler.send_header("Sec-WebSocket-Accept", accept)
    handler.end_headers()
    handler.wfile.flush()
    handler.close_connection = True

    sock = handler.connection
    container = f"clab-{settings.lab_name}-{device}"
    master, slave = pty.openpty()
    proc = subprocess.Popen(["docker", "exec", "-it", container, "sh", "-c", SHELL],
                            stdin=slave, stdout=slave, stderr=slave, start_new_session=True, close_fds=True)
    os.close(slave)
    t0 = time.time()
    _audit(settings, {"ts": t0, "device": device, "mode": "pty", "cmd": "oturum açıldı"})
    busy = lab_busy(settings.state_dir)
    if busy:
        warn = f"\r\n\x1b[33m! uyarı: lab'da deney çalışıyor ({busy}); yaptığın değişiklik ölçümü etkiler\x1b[0m\r\n"
        sock.sendall(_frame(warn.encode()))
    reader = _Reader(sock)
    try:
        while proc.poll() is None:
            r, _, _ = select.select([sock, master], [], [], 1.0)
            if master in r:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                sock.sendall(_frame(data))
            if sock in r:
                opcode, data = reader.read()
                if opcode == 8:                       # kapat
                    break
                if opcode == 9:                       # ping → pong
                    sock.sendall(_frame(data, 10))
                elif opcode == 1:                     # metin: denetim mesajı (pencere boyutu)
                    msg = json.loads(data or b"{}")
                    if msg.get("type") == "resize":
                        rows, cols = int(msg.get("rows", 24)), int(msg.get("cols", 80))
                        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                elif opcode in (0, 2):                # ikili: klavye girdisi
                    os.write(master, data)
    except (ConnectionError, OSError, ValueError):
        pass
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGHUP)
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
        os.close(master)
        try:
            sock.sendall(_frame(b"", 8))
        except OSError:
            pass
        _audit(settings, {"ts": time.time(), "device": device, "mode": "pty", "cmd": "oturum kapandı",
                          "ms": round((time.time() - t0) * 1000)})

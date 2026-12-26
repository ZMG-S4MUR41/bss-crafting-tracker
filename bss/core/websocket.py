"""A small websocket client (RFC 6455) over TLS: text messages both ways, for a program that keeps one connection open.

Python has none of its own. It knows nothing of who is at the other end. One thread does all of the reading and writing.
"""

import base64
import functools
import hashlib
import os
import socket
import ssl
import struct
import time
from urllib.parse import urlsplit

MOST_HEADER = 64 * 1024
MOST_MESSAGE = 16 * 1024 * 1024
SEND_S = 10  # a send that takes longer: the connection is dead
BYE_S = 2    # for the other end to answer a goodbye
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # the standard's own
MORE, TEXT, BINARY, CLOSE, PING, PONG = 0, 1, 2, 8, 9, 10


class Closed(Exception):
    """The connection is over. code: the one the other end gave, or None when it just broke off."""

    def __init__(self, code=None):
        super().__init__(f"connection closed ({code})")
        self.code = code


@functools.cache
def _tls():
    return ssl.create_default_context()


def connect(url, timeout=10):
    """A WebSocket for a wss:// address, or Closed. Every wait on the way takes at most timeout."""
    at = urlsplit(url)
    if at.scheme != "wss" or not at.hostname:
        raise ValueError("not a wss:// address")
    sock = None
    try:
        sock = socket.create_connection((at.hostname, at.port or 443), timeout)
        sock = _tls().wrap_socket(sock, server_hostname=at.hostname)
        host = at.hostname + (f":{at.port}" if at.port else "")
        return WebSocket(sock, shake_hands(sock, host, (at.path or "/") + (f"?{at.query}" if at.query else ""), timeout))
    except (OSError, Closed) as e:
        if sock is not None:
            sock.close()
        raise e if isinstance(e, Closed) else Closed() from None


def shake_hands(sock, host, target, timeout=10):
    """Ask for the websocket. Returns what came after the answer already, or raises Closed when it isn't a yes."""
    key = base64.b64encode(os.urandom(16)).decode()
    sock.settimeout(timeout)
    sock.sendall(f"GET {target} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode("ascii"))
    got, end = bytearray(), time.monotonic() + timeout
    while b"\r\n\r\n" not in got:
        part = sock.recv(4096) if len(got) <= MOST_HEADER and time.monotonic() < end else b""
        if not part:
            raise Closed()
        got += part
    head, _, rest = bytes(got).partition(b"\r\n\r\n")
    status, *lines = head.decode("latin-1").split("\r\n")
    said = {}
    for line in lines:
        name, _, value = line.partition(":")
        said[name.strip().lower()] = value.strip()
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    if (status.split()[1:2] != ["101"] or said.get("upgrade", "").lower() != "websocket"
            or "upgrade" not in [w.strip() for w in said.get("connection", "").lower().split(",")]
            or said.get("sec-websocket-accept") != accept):
        raise Closed()
    return rest


class WebSocket:
    """An open connection. sock: a connected socket after the handshake; rest: what was read from it already."""

    def __init__(self, sock, rest=b""):
        self.sock, self.buffer = sock, bytearray(rest)
        self.parts, self.size = None, 0  # of a message that comes in several frames
        self.over = None  # the Closed this ended with

    def recv(self, timeout):
        """The next text message, or None when none is there within timeout seconds; half of one stays for the next
        call. Raises Closed."""
        end = time.monotonic() + timeout
        while True:
            if self.over:
                raise self.over
            frame = self._frame()
            if frame:
                text = self._take(*frame)
                if text is not None:
                    return text
                continue
            left = end - time.monotonic()
            if left <= 0:
                return None
            try:
                self.sock.settimeout(max(0.001, left))
                part = self.sock.recv(65536)
            except (TimeoutError, ssl.SSLWantReadError):
                return None
            except OSError:
                part = b""
            if not part:
                self._end(None)
            self.buffer += part

    def send(self, text):
        self._send(TEXT, text.encode("utf-8"))

    def close(self, code=1000):
        """Say goodbye and hang up. Nothing happens when it is over already."""
        if self.over:
            return
        try:
            self._send(CLOSE, struct.pack(">H", code))
            end = time.monotonic() + BYE_S
            while time.monotonic() < end:  # hanging up on unread words can lose the goodbye on its way
                self.sock.settimeout(BYE_S)
                if not self.sock.recv(65536):
                    break
        except (OSError, Closed):
            pass
        self._hang_up(None)

    # -- frames

    def _frame(self):
        """(last of its message, kind, content) of the next whole frame, taken out of the buffer; None: not there yet."""
        b = self.buffer
        if len(b) < 2:
            return None
        last, kind, size, at = bool(b[0] & 0x80), b[0] & 0x0F, b[1] & 0x7F, 2
        if b[0] & 0x70 or b[1] & 0x80 or kind not in (MORE, TEXT, BINARY, CLOSE, PING, PONG):
            self._end(None, 1002)  # an extension nobody asked for, or a mask, which only we use
        if kind >= CLOSE and (size > 125 or not last):
            self._end(None, 1002)
        if size >= 126:
            at = 4 if size == 126 else 10
            if len(b) < at:
                return None
            size = int.from_bytes(b[2:at], "big")
        if size + self.size > MOST_MESSAGE:
            self._end(None, 1009)
        if len(b) < at + size:
            return None
        content = bytes(b[at:at + size])
        del b[:at + size]
        return last, kind, content

    def _take(self, last, kind, content):
        """What a frame means. Returns the text when it completes a message."""
        if kind == PING:
            self._send(PONG, content)
        elif kind == CLOSE:
            self._end(int.from_bytes(content[:2], "big") if len(content) >= 2 else None, 1000)
        elif kind != PONG:
            if (kind == MORE) != (self.parts is not None):
                self._end(None, 1002)
            if kind == BINARY:
                self._end(None, 1003)
            self.parts = [*(self.parts or ()), content]
            self.size += len(content)
            if last:
                whole, self.parts, self.size = b"".join(self.parts), None, 0
                try:
                    return whole.decode("utf-8")
                except UnicodeDecodeError:
                    self._end(None, 1007)
        return None

    def _put(self, kind, content):
        size, mask = len(content), os.urandom(4)
        head = bytes([0x80 | kind]) + (bytes([0x80 | size]) if size < 126 else
                                       b"\xfe" + struct.pack(">H", size) if size < 65536 else
                                       b"\xff" + struct.pack(">Q", size))
        self.sock.settimeout(SEND_S)
        self.sock.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(content)))

    def _send(self, kind, content):
        if self.over:
            raise self.over
        try:
            self._put(kind, content)
        except OSError:  # perhaps half of it went out
            self._end(None)

    def _end(self, code, answer=None):
        """It is over: raises Closed(code). answer: what to say to the other end first."""
        if answer:
            try:
                self._put(CLOSE, struct.pack(">H", answer))
            except OSError:
                pass
        self._hang_up(code)
        raise self.over

    def _hang_up(self, code):
        self.over = self.over or Closed(code)
        try:
            self.sock.close()
        except OSError:
            pass

"""The websocket client against the other end of a pair of sockets that are made up: with real ones, even on this
computer alone, a virus scanner may read along and keep a few bytes back."""

import base64
import hashlib
import struct
import threading
import time
import unittest
from unittest import mock

from bss.core import websocket
from bss.core.websocket import BINARY, CLOSE, GUID, MORE, PING, PONG, TEXT, Closed, WebSocket, shake_hands


class Sock:
    """One end of a connection, as far as it is used here."""

    def __init__(self):
        self.news, self.got, self.ended, self.closed = threading.Condition(), bytearray(), False, False
        self.other, self.seconds = None, None

    def settimeout(self, seconds):
        self.seconds = seconds

    def recv(self, most):
        with self.news:
            if self.closed:
                raise OSError("closed")
            if not self.news.wait_for(lambda: self.got or self.ended, self.seconds):
                raise TimeoutError
            part = bytes(self.got[:most])
            del self.got[:most]
            return part

    def sendall(self, data):
        if self.closed or self.other.closed:
            raise OSError("closed")
        with self.other.news:
            self.other.got += data
            self.other.news.notify_all()

    def shutdown(self, _how=None):
        with self.other.news:
            self.other.ended = True
            self.other.news.notify_all()

    def close(self):
        self.closed = True
        self.shutdown()


def frame(kind, content=b"", last=True, more_bits=0, mask=False):
    size = len(content)
    head = bytes([(0x80 if last else 0) | more_bits | kind])
    bit = 0x80 if mask else 0
    head += (bytes([bit | size]) if size < 126 else bytes([bit | 126]) + struct.pack(">H", size) if size < 65536 else
             bytes([bit | 127]) + struct.pack(">Q", size))
    return head + (b"\0\0\0\0" if mask else b"") + content


class Pair(unittest.TestCase):
    def setUp(self):
        self.mine, self.other = Sock(), Sock()
        self.mine.other, self.other.other = self.other, self.mine
        self.other.settimeout(5)
        self.ws = WebSocket(self.mine)

    def exactly(self, n):
        got = b""
        while len(got) < n:
            part = self.other.recv(n - len(got))
            self.assertTrue(part, "hung up")
            got += part
        return got

    def heard(self):
        """(kind, content) of the next frame we sent, which has to be masked."""
        a, b = self.exactly(2)
        self.assertEqual((a & 0xF0, b & 0x80), (0x80, 0x80))
        size = b & 0x7F
        if size > 125:
            size = int.from_bytes(self.exactly(2 if size == 126 else 8), "big")
        mask = self.exactly(4)
        return a & 0x0F, bytes(c ^ mask[i % 4] for i, c in enumerate(self.exactly(size)))

    def closed(self, code, said=None):
        with self.assertRaises(Closed) as e:
            self.ws.recv(2)
        self.assertEqual(e.exception.code, code)
        if said:
            self.assertEqual(self.heard(), (CLOSE, struct.pack(">H", said)))
        with self.assertRaises(Closed) as e:  # and it stays so
            self.ws.recv(0)
        self.assertEqual(e.exception.code, code)
        self.assertRaises(Closed, self.ws.send, "x")
        self.ws.close()


class Frames(Pair):
    def test_texts_of_every_length(self):
        for size in (0, 1, 125, 126, 65535, 65536, 200_000):
            text = "\u00e4" + "x" * size
            sender = threading.Thread(target=self.other.sendall, args=(frame(TEXT, text.encode()),), daemon=True)
            sender.start()
            self.assertEqual(self.ws.recv(5), text)
            sender.join(5)
            sender = threading.Thread(target=self.ws.send, args=(text,), daemon=True)
            sender.start()
            self.assertEqual(self.heard(), (TEXT, text.encode()))
            sender.join(5)

    def test_the_mask_is_another_one_each_time(self):
        self.ws.send("abcd")
        self.ws.send("abcd")
        self.assertNotEqual(self.exactly(10)[2:6], self.exactly(10)[2:6])

    def test_byte_by_byte(self):
        """A wait that ends in the middle of a frame loses nothing."""
        whole = frame(TEXT, b"x" * 130) + frame(TEXT, b"two")
        got = []
        for i in range(len(whole)):
            self.other.sendall(whole[i:i + 1])
            text = self.ws.recv(0.002)
            if text is not None:
                got.append(text)
        self.assertEqual(got + ([self.ws.recv(1)] if len(got) < 2 else []), ["x" * 130, "two"])

    def test_nothing_there(self):
        began = time.monotonic()
        self.assertIsNone(self.ws.recv(0.05))
        self.assertLess(time.monotonic() - began, 1)
        self.assertIsNone(self.ws.recv(0))

    def test_two_at_once(self):
        self.other.sendall(frame(TEXT, b"one") + frame(TEXT, b"two"))
        self.assertEqual([self.ws.recv(1), self.ws.recv(0)], ["one", "two"])

    def test_what_came_with_the_handshake(self):
        self.assertEqual(WebSocket(self.mine, frame(TEXT, b"hello")).recv(0), "hello")

    def test_in_parts_with_a_ping_between(self):
        self.other.sendall(frame(TEXT, b"\xc3", last=False) + frame(PING, b"there?") + frame(MORE, b"\xa4", last=False)
                           + frame(PONG) + frame(MORE, b"!"))
        self.assertEqual(self.ws.recv(1), "\u00e4!")
        self.assertEqual(self.heard(), (PONG, b"there?"))

    def test_the_other_end_closes(self):
        self.other.sendall(frame(CLOSE, struct.pack(">H", 4004) + b"no"))
        self.closed(4004, said=1000)

    def test_it_closes_and_hangs_up_at_once(self):
        """The code still counts when the goodbye can't be answered."""
        self.other.sendall(frame(CLOSE, struct.pack(">H", 4009)))
        with mock.patch.object(self.ws, "_put", side_effect=OSError):
            self.closed(4009)

    def test_it_closes_without_a_code(self):
        self.other.sendall(frame(CLOSE))
        self.closed(None, said=1000)

    def test_it_breaks_off(self):
        self.other.sendall(frame(TEXT, b"half of it")[:5])
        self.other.close()
        self.closed(None)

    def test_a_send_that_does_not_get_through(self):
        self.ws.sock = mock.Mock(sendall=mock.Mock(side_effect=TimeoutError))
        self.assertRaises(Closed, self.ws.send, "x")
        self.ws.sock.settimeout.assert_called_with(websocket.SEND_S)
        self.ws.sock.close.assert_called_once()
        self.assertRaises(Closed, self.ws.recv, 0)

    def test_what_is_not_allowed(self):
        for sent, code in ((frame(TEXT, b"x", more_bits=0x40), 1002), (frame(TEXT, b"x", mask=True), 1002),
                           (frame(PING, last=False), 1002), (frame(PING, b"x" * 126), 1002), (frame(MORE, b"x"), 1002),
                           (frame(TEXT, last=False) + frame(TEXT), 1002), (frame(3), 1002), (frame(BINARY), 1003),
                           (frame(TEXT, b"\xff"), 1007),
                           (b"\x81\x7f" + struct.pack(">Q", websocket.MOST_MESSAGE + 1), 1009)):
            with self.subTest(sent[:12]):
                self.setUp()
                self.other.sendall(sent)
                self.closed(None, said=code)

    def test_too_much_in_parts(self):
        with mock.patch.object(websocket, "MOST_MESSAGE", 100):
            self.other.sendall(frame(TEXT, b"x" * 60, last=False) + frame(MORE, b"x" * 60))
            self.closed(None, said=1009)

    def test_closing(self):
        def answer():
            heard.append(self.heard())
            self.other.sendall(frame(TEXT, b"unread") + frame(CLOSE, struct.pack(">H", 1000)))
            self.other.close()
        heard = []
        other = threading.Thread(target=answer, daemon=True)
        other.start()
        self.ws.close(1000)
        other.join(5)
        self.assertEqual(heard, [(CLOSE, struct.pack(">H", 1000))])
        self.ws.close(1000)  # nothing more
        self.assertRaises(Closed, self.ws.recv, 0)

    def test_closing_one_that_hangs(self):
        began = time.monotonic()
        with mock.patch.object(websocket, "BYE_S", 0.05):
            self.ws.close(4000)
        self.assertLess(time.monotonic() - began, 1)


class Handshake(Pair):
    def shake(self, answer):
        """What shake_hands does with the server's answer(key's reply)."""
        asked = []

        def serve():
            got = b""
            while b"\r\n\r\n" not in got:
                got += self.other.recv(4096)
            asked.append(got.decode())
            key = next(line[19:] for line in got.decode().split("\r\n") if line.startswith("Sec-WebSocket-Key: "))
            self.other.sendall(answer(base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()))
            self.other.shutdown()
        server = threading.Thread(target=serve, daemon=True)
        server.start()
        try:
            return shake_hands(self.mine, "example.com", "/?v=10", 5)
        finally:
            server.join(5)
            self.asked = asked[0]

    @staticmethod
    def yes(reply, status="101 Switching Protocols", upgrade="WebSocket", connection="keep-alive, Upgrade"):
        return (f"HTTP/1.1 {status}\r\nupgrade: {upgrade}\r\nCONNECTION: {connection}\r\n"
                f"Sec-WebSocket-Accept: {reply}\r\n\r\n").encode()

    def test_a_good_one(self):
        self.assertEqual(self.shake(lambda reply: self.yes(reply) + b"\x81\x02hi"), b"\x81\x02hi")
        self.assertTrue(self.asked.startswith("GET /?v=10 HTTP/1.1\r\nHost: example.com\r\n"))
        self.assertIn("Sec-WebSocket-Version: 13\r\n", self.asked)

    def test_bad_ones(self):
        for answer in (lambda r: self.yes("wrong"), lambda r: self.yes(r, status="200 OK"),
                       lambda r: self.yes(r, upgrade="h2"), lambda r: self.yes(r, connection="close"), lambda r: b"",
                       lambda r: b"HTTP/1.1 101 x\r\n", lambda r: b"\r\n\r\n",
                       lambda r: b"HTTP/1.1 101 x\r\nx: " + b"y" * (websocket.MOST_HEADER + 9000)):
            self.setUp()
            self.assertRaises(Closed, self.shake, answer)

    def test_connecting(self):
        for url in ("ws://example.com", "https://example.com", "wss://"):
            self.assertRaises(ValueError, websocket.connect, url)
        with mock.patch.object(websocket.socket, "create_connection", side_effect=OSError("secret")):
            with self.assertRaises(Closed) as e:
                websocket.connect("wss://example.com/?x")
            self.assertNotIn("secret", str(e.exception))
        plain = mock.Mock()
        plain.wrap_socket = lambda sock, server_hostname: self.names.append(server_hostname) or sock
        self.names = []
        with mock.patch.object(websocket.socket, "create_connection", return_value=self.mine) as made, \
                mock.patch.object(websocket, "_tls", lambda: plain), \
                mock.patch.object(websocket, "shake_hands", return_value=frame(TEXT, b"hi")) as shaken:
            ws = websocket.connect("wss://a.example.com/x?v=10")
        self.assertEqual((made.call_args.args[0], self.names), (("a.example.com", 443), ["a.example.com"]))
        self.assertEqual(shaken.call_args.args[1:3], ("a.example.com", "/x?v=10"))
        self.assertEqual(ws.recv(0), "hi")

    def test_certificates_are_checked(self):
        import ssl
        tls = websocket._tls()
        self.assertTrue(tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED)


if __name__ == "__main__":
    unittest.main()

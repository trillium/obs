#!/usr/bin/env python3
"""Print one chat-ready line about the current rowing session (stdlib only).

Firebot's !rowing command runs this and posts what it prints. It reads the
pm5-ha-bridge's WebSocket (the same feed the rowing overlay uses): the bridge
sends its last reading when a client connects, then a message per update.
Always exits 0 and prints something, so the command never posts an empty line.

  rowing-snapshot.py [--host HOST] [--port 8765] [--wait SECONDS]
"""

import argparse
import base64
import json
import os
import socket
import sys

DEFAULT_HOST = "mini1.hippo-tilapia.ts.net"  # the bridge host on the tailnet
DEFAULT_PORT = 8765
NO_SESSION = "Nobody is rowing right now."


class Reader:
    """Socket reader that keeps bytes read past the handshake: the bridge
    sends its first frame right behind the 101 response, often in one packet."""

    def __init__(self, sock):
        self.sock, self.buf = sock, b""

    def read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed mid-frame")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def read_until(self, marker):
        while marker not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed during handshake")
            self.buf += chunk
        head, _, self.buf = self.buf.partition(marker)
        return head


def read_text_frame(reader):
    """Next text frame from the server, skipping control frames."""
    while True:
        b1, b2 = reader.read(2)
        opcode, length = b1 & 0x0F, b2 & 0x7F
        if length == 126:
            length = int.from_bytes(reader.read(2), "big")
        elif length == 127:
            length = int.from_bytes(reader.read(8), "big")
        if b2 & 0x80:  # servers do not mask; tolerate it anyway
            mask = reader.read(4)
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(reader.read(length)))
        else:
            data = reader.read(length) if length else b""
        if opcode == 0x8:
            raise ConnectionError("server closed the WebSocket")
        if opcode == 0x1:
            return data.decode("utf-8", "replace")


def fetch_reading(host, port, wait):
    """First JSON reading the bridge sends, or None if it stays silent."""
    key = base64.b64encode(os.urandom(16)).decode()
    request = ("GET /ws HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n" % (host, port, key))
    with socket.create_connection((host, port), timeout=wait) as sock:
        sock.settimeout(wait)
        sock.sendall(request.encode())
        reader = Reader(sock)
        head = reader.read_until(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("no WebSocket upgrade")
        try:
            return json.loads(read_text_frame(reader))
        except socket.timeout:
            return None


def format_elapsed(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, secs)
    return "%d:%02d" % (minutes, secs)


def describe(reading):
    """One chat line from a bridge reading (see feed-doctor for its fields)."""
    if not reading or not reading.get("connected"):
        return NO_SESSION
    parts = []
    if reading.get("elapsed_time_s") is not None:
        parts.append("%s rowed" % format_elapsed(reading["elapsed_time_s"]))
    if reading.get("distance_m") is not None:
        parts.append("%s m" % format(int(reading["distance_m"]), ","))
    if reading.get("split"):
        parts.append("split %s /500m" % reading["split"])
    if reading.get("stroke_rate") is not None:
        parts.append("%s spm" % reading["stroke_rate"])
    return "Rowing now: " + ", ".join(parts) if parts else NO_SESSION


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--wait", type=float, default=4.0,
                        help="seconds to wait for the bridge (default 4)")
    args = parser.parse_args()
    try:
        print(describe(fetch_reading(args.host, args.port, args.wait)))
    except Exception:
        print("The rowing feed is not reachable right now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

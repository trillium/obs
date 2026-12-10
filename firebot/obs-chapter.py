#!/usr/bin/env python3
"""Add a chapter to OBS's current recording through obs-websocket (stdlib only).

What Firebot's "Mark moment" preset runs. Needs OBS recording to Hybrid MP4
or Hybrid MOV; other formats have no chapters and OBS answers with an error.

  python3 obs-chapter.py --note-urlencoded=<text>   # the note, URL-encoded
  python3 obs-chapter.py --note "my note"

The note arrives URL-encoded from Firebot because Run Program splits its
argument text on spaces and quotes, and a viewer-typed note must not be able
to change how that line is split.

The obs-websocket port and password come from OBS's own config file at run
time; they never appear on a command line.
"""

import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import sys
import urllib.parse
from pathlib import Path

DEFAULT_CONFIG = (Path.home() / "Library/Application Support/obs-studio"
                  / "plugin_config/obs-websocket/config.json")
DEFAULT_NOTE = "Marked moment"
MAX_NOTE = 140  # Twitch's marker description limit; the chapter reuses the text
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class ObsError(Exception):
    pass


def recv_exact(sock, count):
    data = b""
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ObsError("OBS closed the connection")
        data += chunk
    return data


def send_text(sock, text):
    """One masked text frame, as a client must send."""
    payload = text.encode()
    header = bytearray([0x81])
    if len(payload) < 126:
        header.append(0x80 | len(payload))
    elif len(payload) < 65536:
        header += bytes([0x80 | 126]) + struct.pack(">H", len(payload))
    else:
        header += bytes([0x80 | 127]) + struct.pack(">Q", len(payload))
    mask = os.urandom(4)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(bytes(header) + mask + masked)


def recv_text(sock):
    first, second = recv_exact(sock, 2)
    length = second & 0x7F
    if length == 126:
        (length,) = struct.unpack(">H", recv_exact(sock, 2))
    elif length == 127:
        (length,) = struct.unpack(">Q", recv_exact(sock, 8))
    if second & 0x80:
        mask = recv_exact(sock, 4)
        raw = recv_exact(sock, length)
        raw = bytes(b ^ mask[i % 4] for i, b in enumerate(raw))
    else:
        raw = recv_exact(sock, length)
    if first & 0x0F == 0x8:
        code = struct.unpack(">H", raw[:2])[0] if len(raw) >= 2 else 0
        raise ObsError("OBS closed the connection (code %d)" % code)
    return raw.decode()


def handshake(sock, host, port):
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall(("GET / HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
                  "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                  "Sec-WebSocket-Version: 13\r\n"
                  "Sec-WebSocket-Protocol: obswebsocket.json\r\n\r\n"
                  % (host, port, key)).encode())
    # One byte at a time: OBS may send its Hello frame right behind the
    # headers, and a bigger read would swallow it.
    response = b""
    while not response.endswith(b"\r\n\r\n"):
        chunk = sock.recv(1)
        if not chunk:
            raise ObsError("OBS closed the connection during the handshake")
        response += chunk
    if b" 101 " not in response.split(b"\r\n")[0]:
        raise ObsError("OBS did not accept the websocket upgrade")
    expect = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest())
    if expect not in response:
        raise ObsError("OBS sent a bad websocket accept key")


def auth_string(password, salt, challenge):
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


def request(host, port, password, request_type, request_data, timeout=5):
    """Identify, send one request, return its response dict."""
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        raise ObsError("cannot reach OBS at %s:%d (%s); is OBS running with the "
                       "websocket server on?" % (host, port, exc))
    with sock:
        try:
            return talk(sock, host, port, password, request_type, request_data)
        except socket.timeout:
            raise ObsError("OBS did not answer within %d seconds" % timeout)


def talk(sock, host, port, password, request_type, request_data):
    handshake(sock, host, port)
    hello = json.loads(recv_text(sock))
    identify = {"rpcVersion": 1}
    challenge = hello["d"].get("authentication")
    if challenge:
        identify["authentication"] = auth_string(
            password, challenge["salt"], challenge["challenge"])
    send_text(sock, json.dumps({"op": 1, "d": identify}))
    # OBS closes with 4007 on any request sent before it identifies us.
    reply = json.loads(recv_text(sock))
    if reply.get("op") != 2:
        raise ObsError("OBS did not identify us")
    send_text(sock, json.dumps({"op": 6, "d": {
        "requestType": request_type, "requestId": "mark",
        "requestData": request_data}}))
    while True:
        message = json.loads(recv_text(sock))
        if message.get("op") == 7:
            return message["d"]


def read_config(path):
    try:
        cfg = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise ObsError("cannot read the obs-websocket config at %s (%s)" % (path, exc))
    return int(cfg.get("server_port", 4455)), cfg.get("server_password", "")


def clean_note(note):
    note = " ".join(note.split())[:MAX_NOTE]
    return note or DEFAULT_NOTE


def add_chapter(note, config=DEFAULT_CONFIG, host="127.0.0.1", port=None):
    cfg_port, password = read_config(config)
    reply = request(host, port or cfg_port, password, "CreateRecordChapter",
                    {"chapterName": clean_note(note)})
    status = reply.get("requestStatus", {})
    if not status.get("result"):
        raise ObsError("OBS refused the chapter: %s" % status.get("comment", status))
    return clean_note(note)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--note", default="")
    group.add_argument("--note-urlencoded", default="")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG),
                        help="obs-websocket config.json (tests use a scratch one)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)
    note = args.note or urllib.parse.unquote(args.note_urlencoded)
    try:
        name = add_chapter(note, args.config, args.host, args.port)
    except ObsError as exc:
        print("obs-chapter: %s" % exc, file=sys.stderr)
        return 1
    print("chapter added: %s" % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())

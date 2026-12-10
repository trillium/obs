#!/usr/bin/env python3
"""Print one chat-ready line for !now and !project (stdlib only).

  now-command.py set <percent-encoded text>   # !now <text>: store the line
  now-command.py show                         # !project: read it back

Firebot passes the viewer's words percent-encoded ($encodeForUrl) so that no
character in them can reach the program's argument parsing. The control
center keeps the line at /api/now and refuses a write that does not come from
this machine, so this must run on the machine that serves it. Always exits 0
and prints something, so the command never posts an empty line.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import unquote

URL = os.environ.get("OCC_NOW_URL", "http://127.0.0.1:7400/api/now")
MAX_LENGTH = 80
NOTHING = "The streamer has not said what they are working on yet."
UNREACHABLE = "The Now overlay is not reachable right now."
USAGE = "Usage: !now <what you are working on, up to %d characters>" % MAX_LENGTH


def clean(text):
    return " ".join(text.split())


def call(body=None, timeout=3.0):
    data = None if body is None else json.dumps({"text": body}).encode()
    request = urllib.request.Request(
        URL, data=data, method="GET" if data is None else "POST",
        headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def show():
    try:
        text = clean(str(call().get("text", "")))
    except (OSError, ValueError):
        return UNREACHABLE
    return "Working on: " + text if text else NOTHING


def set_text(encoded):
    text = clean(unquote(encoded))
    if not text:
        return USAGE
    if len(text) > MAX_LENGTH:
        return "That is %d characters; the limit is %d." % (len(text), MAX_LENGTH)
    try:
        call(text)
    except urllib.error.HTTPError:
        return "The Now overlay refused that."
    except (OSError, ValueError):
        return UNREACHABLE
    return "Now working on: " + text


def main(argv):
    if len(argv) >= 2 and argv[1] == "set":
        return set_text(" ".join(argv[2:]))
    return show()


if __name__ == "__main__":
    print(main(sys.argv))

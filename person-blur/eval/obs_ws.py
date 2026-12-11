"""Minimal obs-websocket v5 client: Identify with sha256 auth, then request/response.

Event frames (op 5) that arrive while a reply is awaited are kept in `events`.
"""
import base64
import hashlib
import json
import os
import uuid

import websocket  # websocket-client

CONFIG = os.path.expanduser("~/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json")


class ObsError(RuntimeError):
    pass


class Obs:
    def __init__(self, host="127.0.0.1", port=None, password=None, timeout=10):
        if port is None or password is None:
            with open(CONFIG) as f:
                cfg = json.load(f)
            port = port or cfg.get("server_port", 4455)
            password = password if password is not None else cfg.get("server_password", "")
        self.events = []
        self.ws = websocket.create_connection(f"ws://{host}:{port}", timeout=timeout)
        hello = json.loads(self.ws.recv())
        ident = {"op": 1, "d": {"rpcVersion": 1, "eventSubscriptions": 1 << 6 | 1 << 8 | 1}}
        auth = hello["d"].get("authentication")
        if auth:
            secret = base64.b64encode(hashlib.sha256((password + auth["salt"]).encode()).digest()).decode()
            ident["d"]["authentication"] = base64.b64encode(
                hashlib.sha256((secret + auth["challenge"]).encode()).digest()
            ).decode()
        self.ws.send(json.dumps(ident))
        while True:
            msg = json.loads(self.ws.recv())
            if msg["op"] == 2:
                return
            if msg["op"] == 5:
                self.events.append(msg["d"])

    def call(self, request_type, data=None, ok_codes=()):
        rid = uuid.uuid4().hex
        self.ws.send(json.dumps({"op": 6, "d": {"requestType": request_type, "requestId": rid, "requestData": data or {}}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg["op"] == 5:
                self.events.append(msg["d"])
            elif msg["op"] == 7 and msg["d"]["requestId"] == rid:
                st = msg["d"]["requestStatus"]
                if not st["result"] and st["code"] not in ok_codes:
                    raise ObsError(f"{request_type}: {st.get('comment')} (code {st['code']})")
                return msg["d"].get("responseData") or {}

    def wait_event(self, event_type, match=None, timeout=30):
        import time

        end = time.time() + timeout
        while True:
            for i, e in enumerate(self.events):
                if e["eventType"] == event_type and (match is None or match(e["eventData"])):
                    return self.events.pop(i)["eventData"]
            left = end - time.time()
            if left <= 0:
                raise ObsError(f"timed out waiting for {event_type}")
            self.ws.settimeout(left)
            msg = json.loads(self.ws.recv())
            if msg["op"] == 5:
                self.events.append(msg["d"])

    def close(self):
        self.ws.close()

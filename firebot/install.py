#!/usr/bin/env python3
"""Merge the firebot/setup/ files into a Firebot profile (stdlib only).

  python3 firebot/install.py --confirmed-offline            # the Main profile
  python3 firebot/install.py --confirmed-offline --dry-run  # show, change nothing

Safety, in order: refuses unless you pass --confirmed-offline (never import
while live), takes the shared stream-edit lock (mkdir
~/.local/state/stream-edits.lock; --lock-held if the caller already holds it),
refuses while any Firebot runs, copies the whole profile to <data>/backups/ first, then merges.
Merging is by id and idempotent: it replaces its own records, keeps yours,
and never resets the rotation counter's value.

--no-chat installs a chat-silent copy for local tests: every Chat effect
becomes a Log Message, so nothing can post to Twitch.
"""

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETUP = HERE / "setup"
DEFAULT_DATA = Path.home() / "Library/Application Support/Firebot/v5"
DEFAULT_LOCK = Path.home() / ".local/state/stream-edits.lock"
NOW_SCRIPT = "now-command.py"  # installed beside the rowing script
SNAPSHOT_DEST = Path.home() / ".local/share/firebot-basics/rowing-snapshot.py"
CHAPTER_DEST = Path.home() / ".local/share/firebot-basics/obs-chapter.py"
HOME_TOKEN = "__HOME__"
BRIDGE_TOKEN = "__BRIDGE_URL__"
CURRENCY_TOKEN = "__CURRENCY_ID__"
DEFAULT_BRIDGE_URL = "http://mini1.hippo-tilapia.ts.net:8765"
DEFAULT_OBS_CONFIG = (Path.home() / "Library/Application Support/obs-studio"
                      / "plugin_config/obs-websocket/config.json")
FIREBOT_BINARY = "Firebot.app/Contents/MacOS/Firebot v5"


class InstallError(Exception):
    pass


def load(path, default):
    if not path.exists():
        return copy.deepcopy(default)
    text = path.read_text().strip()
    return json.loads(text) if text else copy.deepcopy(default)


def silence_chat(node):
    """Swap each Chat effect for a Log Message carrying the same text."""
    if isinstance(node, dict):
        if node.get("type") == "firebot:chat":
            return {"id": node["id"], "type": "firebot:log-message", "active": True,
                    "logLevel": "Info", "logMessage": "[no-chat] " + node["message"]}
        return {k: silence_chat(v) for k, v in node.items()}
    if isinstance(node, list):
        return [silence_chat(v) for v in node]
    return node


def replace_tokens(node, tokens):
    if isinstance(node, str):
        for token, value in tokens.items():
            node = node.replace(token, value)
        return node
    if isinstance(node, dict):
        return {k: replace_tokens(v, tokens) for k, v in node.items()}
    if isinstance(node, list):
        return [replace_tokens(v, tokens) for v in node]
    return node


def read_obs_websocket(config_path):
    """obs-websocket's own settings as Firebot's OBS integration takes them.

    The password is read from OBS's config and goes only into the returned
    dict, which build_plan writes to the profile's integrations.json (Firebot
    keeps integration settings there). It is never printed or logged here."""
    try:
        config = json.loads(Path(config_path).read_text())
    except (OSError, ValueError) as exc:
        raise InstallError("cannot read the obs-websocket config at %s (%s)"
                           % (config_path, type(exc).__name__))
    if not config.get("server_enabled"):
        raise InstallError("obs-websocket's server is switched off in OBS")
    if not config.get("auth_required") or not config.get("server_password"):
        raise InstallError("obs-websocket has no password set; set one in OBS "
                           "(Tools > WebSocket Server Settings) so Firebot can sign in")
    return {"websocketSettings": {"ipAddress": "127.0.0.1",
                                  "port": int(config.get("server_port", 4455)),
                                  "password": config["server_password"]},
            "misc": {"logging": False}}


def merge_integrations(existing, obs_settings):
    merged = copy.deepcopy(existing)
    merged["OBS"] = {**merged.get("OBS", {}), "userSettings": obs_settings, "linked": True}
    return merged


def merge_commands(existing, incoming):
    merged = {"customCommands": {}, "systemCommandOverrides": {}}
    merged.update(existing)
    merged["customCommands"] = {**existing.get("customCommands", {}),
                                **incoming["customCommands"]}
    merged["systemCommandOverrides"] = {**existing.get("systemCommandOverrides", {}),
                                        **incoming["systemCommandOverrides"]}
    taken = {}
    for cmd in merged["customCommands"].values():
        if cmd.get("active", True):
            other = taken.setdefault(cmd["trigger"], cmd["id"])
            if other != cmd["id"]:
                raise InstallError("trigger %s is already used by another active "
                                   "custom command" % cmd["trigger"])
    return merged


def merge_events(existing, incoming):
    merged = dict(existing)
    ours = {e["id"]: e for e in incoming["mainEvents"]}
    kept = []
    for event in existing.get("mainEvents", []):
        if event["id"] in ours:
            # The streamer may have switched an alert on or off since the
            # last import (the Affiliate switch); keep their choice.
            ours[event["id"]]["active"] = event.get("active", ours[event["id"]]["active"])
        else:
            kept.append(event)
    merged["mainEvents"] = kept + list(ours.values())
    return merged


def merge_settings(existing, incoming):
    merged = copy.deepcopy(existing)
    section = merged.setdefault("settings", {})
    for key, value in incoming["settings"].items():
        if isinstance(value, list):
            section[key] = list(section.get(key, [])) + [
                v for v in value if v not in section.get(key, [])]
        else:
            section[key] = value
    return merged


def merge_by_id(existing, incoming):
    return {**existing, **incoming}


def merge_currency(existing, incoming):
    """Add our currency unless the profile already has one by that name; the
    commands then use the profile's own (see currency_id)."""
    merged = dict(existing)
    for cid, currency in incoming.items():
        if not any(c.get("name") == currency["name"] for c in existing.values()):
            merged[cid] = currency
    return merged


def currency_id(existing, incoming):
    (ours,) = incoming.values()
    for cid, currency in existing.items():
        if currency.get("name") == ours["name"]:
            return cid
    return ours["id"]


def merge_counters(existing, incoming):
    merged = dict(existing)
    names = {c.get("name"): cid for cid, c in existing.items()}
    for cid, counter in incoming.items():
        if cid in existing:
            # Refresh our definition but keep the live value: it says which
            # message the timer posts next.
            merged[cid] = {**counter, "value": existing[cid].get("value", counter["value"])}
            continue
        if counter["name"] in names:
            raise InstallError("a counter named %s already exists" % counter["name"])
        merged[cid] = counter
    return merged


def build_plan(profile, no_chat, tokens, obs_settings=None):
    """(target path, merged content) for every file this import touches."""
    plan = []
    specs = [
        ("commands.json", profile / "chat/commands.json", {}, merge_commands),
        ("events.json", profile / "events/events.json", {}, merge_events),
        ("effectqueues.json", profile / "effects/effectqueues.json", {}, merge_by_id),
        ("timers.json", profile / "timers.json", {}, merge_by_id),
        ("counters.json", profile / "counters/counters.json", {}, merge_counters),
        ("settings.json", profile / "settings.json", {}, merge_settings),
        ("presets.json", profile / "effects/preset-effect-lists.json", {}, merge_by_id),
        ("currency.json", profile / "currency/currency.json", {}, merge_currency),
    ]
    # The commands and presets name the currency by id, so settle which one
    # (ours, or one the profile already has under that name) before the rest.
    currency_target = profile / "currency/currency.json"
    incoming_currency = json.loads((SETUP / "currency.json").read_text())
    tokens = {**tokens, CURRENCY_TOKEN: currency_id(load(currency_target, {}),
                                                    incoming_currency)}
    for name, target, default, merge in specs:
        incoming = json.loads((SETUP / name).read_text())
        if no_chat:
            incoming = silence_chat(incoming)
        incoming = replace_tokens(incoming, tokens)
        plan.append((target, merge(load(target, default), incoming)))
    if obs_settings is not None:
        target = profile / "integrations.json"
        plan.append((target, merge_integrations(load(target, {}), obs_settings)))
    return plan


def firebot_running(ps_output=None):
    """True if any Firebot main process runs, whatever data directory it uses:
    Firebot ignores --fbuser-data-directory when it is the first argument, so
    the flag cannot be trusted to say which profile a process has open."""
    if ps_output is None:
        ps_output = subprocess.run(["ps", "-axo", "args="],
                                   capture_output=True, text=True).stdout
    return any(FIREBOT_BINARY in line for line in ps_output.splitlines())


class StreamEditLock:
    """mkdir lock shared with every other stream-tooling edit on this Mac."""

    def __init__(self, path, held):
        self.path, self.held, self.mine = path, held, False

    def __enter__(self):
        if self.held:
            if not self.path.is_dir():
                raise InstallError("--lock-held given but %s does not exist" % self.path)
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.mkdir()
        except FileExistsError:
            raise InstallError("stream-edit lock %s is held by another edit" % self.path)
        self.mine = True
        return self

    def __exit__(self, *exc):
        if self.mine:
            self.path.rmdir()


def backup_profile(profile, data_dir):
    # Microseconds keep two imports within the same second from colliding.
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-%06d" % (time.time_ns() // 1000 % 1000000)
    dest = data_dir / "backups" / ("firebot-basics-%s" % stamp) / profile.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(profile, dest)
    return dest


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    # The temp file is private from its first byte: integrations.json holds
    # the OBS password.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(data, indent=4, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA,
                        help="Firebot v5 data directory (default: the app's)")
    parser.add_argument("--profile", default="Main")
    parser.add_argument("--confirmed-offline", action="store_true",
                        help="I checked the channel is not live")
    parser.add_argument("--lock-held", action="store_true",
                        help="the caller already holds the stream-edit lock")
    parser.add_argument("--lock-dir", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--rowing-script-dest", type=Path, default=SNAPSHOT_DEST)
    parser.add_argument("--chapter-script-dest", type=Path, default=CHAPTER_DEST)
    parser.add_argument("--no-chat", action="store_true")
    parser.add_argument("--bridge-url", default=DEFAULT_BRIDGE_URL,
                        help="the PM5 bridge !goal sends PUT /api/options to")
    parser.add_argument("--obs-config", type=Path, default=DEFAULT_OBS_CONFIG,
                        help="obs-websocket's config.json, where the password is read")
    parser.add_argument("--no-obs", action="store_true",
                        help="leave Firebot's OBS integration settings alone")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    profile = args.data_dir / "profiles" / args.profile
    try:
        if not args.confirmed_offline:
            raise InstallError("pass --confirmed-offline once you checked the channel "
                               "is not live; never import while streaming")
        if not profile.is_dir():
            raise InstallError("no profile at %s" % profile)
        home = str(Path.home())
        # Lock first: the merge below is read-modify-write, so reading the
        # profile before taking the lock would let another editor's change be
        # overwritten by a stale merge.
        lock = nullcontext() if args.dry_run else StreamEditLock(args.lock_dir, args.lock_held)
        with lock:
            if firebot_running():
                raise InstallError("Firebot is running; quit it first (it rewrites its "
                                   "files on exit)")
            obs_settings = None if args.no_obs else read_obs_websocket(args.obs_config)
            plan = build_plan(profile, args.no_chat,
                              {HOME_TOKEN: home, BRIDGE_TOKEN: args.bridge_url.rstrip("/")},
                              obs_settings)
            if args.dry_run:
                for target, _ in plan:
                    print("would write", target)
                print("would copy", HERE / "rowing-snapshot.py", "->", args.rowing_script_dest)
                print("would copy", HERE / NOW_SCRIPT, "->", args.rowing_script_dest.parent / NOW_SCRIPT)
                print("would copy", HERE / "obs-chapter.py", "->", args.chapter_script_dest)
                return 0
            backup = backup_profile(profile, args.data_dir)
            print("backup:", backup)
            for target, content in plan:
                write_json(target, content)
                print("wrote", target)
            args.rowing_script_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(HERE / "rowing-snapshot.py", args.rowing_script_dest)
            print("installed", args.rowing_script_dest)
            shutil.copy2(HERE / NOW_SCRIPT, args.rowing_script_dest.parent / NOW_SCRIPT)
            print("installed", args.rowing_script_dest.parent / NOW_SCRIPT)
            shutil.copy2(HERE / "obs-chapter.py", args.chapter_script_dest)
            print("installed", args.chapter_script_dest)
    except InstallError as exc:
        print("install.py: " + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

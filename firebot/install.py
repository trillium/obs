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
HOME_TOKEN = "__HOME__"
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


def replace_home(node, home):
    if isinstance(node, str):
        return node.replace(HOME_TOKEN, home)
    if isinstance(node, dict):
        return {k: replace_home(v, home) for k, v in node.items()}
    if isinstance(node, list):
        return [replace_home(v, home) for v in node]
    return node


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


def build_plan(profile, no_chat, home):
    """(target path, merged content) for every file this import touches."""
    plan = []
    specs = [
        ("commands.json", profile / "chat/commands.json", {}, merge_commands),
        ("events.json", profile / "events/events.json", {}, merge_events),
        ("effectqueues.json", profile / "effects/effectqueues.json", {}, merge_by_id),
        ("timers.json", profile / "timers.json", {}, merge_by_id),
        ("counters.json", profile / "counters/counters.json", {}, merge_counters),
        ("settings.json", profile / "settings.json", {}, merge_settings),
    ]
    for name, target, default, merge in specs:
        incoming = json.loads((SETUP / name).read_text())
        if no_chat:
            incoming = silence_chat(incoming)
        incoming = replace_home(incoming, home)
        plan.append((target, merge(load(target, default), incoming)))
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
    tmp.write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n")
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
    parser.add_argument("--no-chat", action="store_true")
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
            plan = build_plan(profile, args.no_chat, home)
            if args.dry_run:
                for target, _ in plan:
                    print("would write", target)
                print("would copy", HERE / "rowing-snapshot.py", "->", args.rowing_script_dest)
                print("would copy", HERE / NOW_SCRIPT, "->", args.rowing_script_dest.parent / NOW_SCRIPT)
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
    except InstallError as exc:
        print("install.py: " + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

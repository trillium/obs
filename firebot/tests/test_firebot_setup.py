"""Tests for the firebot/ setup files, importer and rowing snapshot.

Run: python3 firebot/tests/test_firebot_setup.py
"""

import importlib.util
import json
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

FIREBOT = Path(__file__).resolve().parents[1]
SETUP = FIREBOT / "setup"


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, FIREBOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(name):
    return json.loads((SETUP / name).read_text())


def walk(node):
    yield node
    if isinstance(node, dict):
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


class SetupFiles(unittest.TestCase):
    def test_files_match_generator(self):
        out = subprocess.run([sys.executable, str(FIREBOT / "build-setup.py"), "--check"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_every_requested_command_exists(self):
        commands = read("commands.json")
        triggers = {c["trigger"] for c in commands["customCommands"].values()}
        # !uptime is Firebot's own system command and stays untouched.
        self.assertEqual(triggers, {"!commands", "!socials", "!discord", "!lurk",
                                    "!rowing", "!voice", "!now", "!project"})
        self.assertNotIn("firebot:uptime", commands["systemCommandOverrides"])

    def test_now_is_streamer_only_and_project_is_for_anyone(self):
        # OBS-22 agent-overlay: "!now <text> (captain) and !project (anyone)".
        cmds = {c["trigger"]: c for c in read("commands.json")["customCommands"].values()}
        (restriction,) = cmds["!now"]["restrictionData"]["restrictions"]
        self.assertEqual((restriction["type"], restriction["mode"], restriction["roleIds"]),
                         ("firebot:permissions", "roles", ["broadcaster"]))
        self.assertEqual(cmds["!project"]["restrictionData"]["restrictions"], [])

    def test_now_passes_the_viewers_words_url_encoded(self):
        now = next(c for c in read("commands.json")["customCommands"].values()
                   if c["trigger"] == "!now")
        self.assertIn("set $encodeForUrl[$arg[all]]", now["effects"]["list"][0]["programArgs"])

    def test_every_variable_is_one_firebot_5_66_7_registers(self):
        # Typed from Firebot's replace-variable list; an unknown name makes
        # Firebot's parser throw "unknown variable" and keep the raw text.
        known = {"arg", "cheerBitsAmount", "counter", "effectOutput", "encodeForHtml",
                 "encodeForUrl", "giftCount", "giftReceiverUsername", "raidViewerCount",
                 "userDisplayName"}
        used = set()
        for name in ("commands.json", "events.json", "timers.json"):
            used |= set(re.findall(r"\$([A-Za-z]+)", (SETUP / name).read_text()))
        self.assertLessEqual(used, known)

    def test_system_commands_would_clash_so_it_is_switched_off(self):
        override = read("commands.json")["systemCommandOverrides"]["firebot:commandlist"]
        self.assertIs(override["active"], False)
        self.assertEqual(override["trigger"], "!commands")

    def test_only_links_found_on_the_channel_panels(self):
        allowed = {"https://trilliumsmith.com/",
                   "https://bsky.app/profile/trillium.is",
                   "https://www.linkedin.com/in/trilliumsmith/"}
        found = set()
        for name in ("commands.json", "events.json", "timers.json"):
            found |= set(re.findall(r"https?://[^\s\"'<>|]+", (SETUP / name).read_text()))
        self.assertEqual(found, allowed)

    def test_discord_is_inactive_and_has_no_link(self):
        discord = next(c for c in read("commands.json")["customCommands"].values()
                       if c["trigger"] == "!discord")
        self.assertIs(discord["active"], False)
        self.assertNotRegex(json.dumps(discord), r"https?://|discord\.gg")

    def test_commands_list_names_only_active_commands(self):
        cmds = read("commands.json")["customCommands"].values()
        listing = next(c for c in cmds if c["trigger"] == "!commands")
        text = listing["effects"]["list"][0]["message"]
        self.assertNotIn("!discord", text)
        for trigger in ("!socials", "!lurk", "!rowing", "!voice", "!uptime", "!now", "!project"):
            self.assertIn(trigger, text)

    def test_timer_is_every_20_minutes_after_10_chat_lines(self):
        (timer,) = read("timers.json").values()
        self.assertEqual(timer["interval"], 20 * 60)  # Firebot stores seconds
        self.assertEqual(timer["requiredChatLines"], 10)
        self.assertIs(timer["onlyWhenLive"], True)
        commands = {c["id"]: c["trigger"]
                    for c in read("commands.json")["customCommands"].values()}
        ran = [commands[n["commandId"]] for n in walk(timer)
               if isinstance(n, dict) and n.get("type") == "firebot:runcommand"]
        self.assertEqual(sorted(ran), ["!commands", "!socials"])

    def test_alerts_follow_and_raid_live_others_idle(self):
        active = {e["eventId"]: e["active"] for e in read("events.json")["mainEvents"]}
        self.assertEqual(active, {
            "follow": True, "raid": True, "sub": False,
            "community-subs-gifted": False, "subs-gifted": False, "cheer": False})

    def test_alerts_target_the_stream_1080p_overlay(self):
        for event in read("events.json")["mainEvents"]:
            (effect,) = event["effects"]["list"]
            self.assertEqual(effect["type"], "firebot:html")
            self.assertEqual(effect["overlayInstance"], "Stream 1080p")

    def test_every_alert_waits_its_turn_in_one_queue_that_outlasts_the_banner(self):
        # Alerts share one screen spot; Firebot runs a list through a queue
        # only when the list names a queue that exists (effect-runner.js).
        (queue,) = read("effectqueues.json").values()
        self.assertEqual(queue["mode"], "custom")  # lists set their own hold time
        events = read("events.json")["mainEvents"]
        self.assertEqual(len(events), 6)
        for event in events:
            (effect,) = event["effects"]["list"]
            self.assertEqual(event["effects"]["queue"], queue["id"])
            # 1 s fade in + banner length + 1 s fade out
            self.assertGreaterEqual(event["effects"]["queueDuration"], effect["length"] + 2)
        raid = next(e for e in events if e["eventId"] == "raid")
        self.assertEqual(raid["effects"]["queuePriority"], "high")

    def test_counter_carries_effect_lists_firebot_runs_on_update(self):
        # Seen live on Firebot 5.66.7: without these the counter update threw
        # "Cannot read properties of undefined (reading 'runMode')".
        (counter,) = read("counters.json").values()
        for key in ("updateEffects", "minimumEffects", "maximumEffects"):
            self.assertEqual(counter[key]["list"], [])

    def test_effect_types_are_ids_firebot_5_66_7_registers(self):
        # Typed from the "Registered Effect firebot:..." lines of Firebot 5.66.7's
        # log; an unknown id is skipped at run time ("Effect definition not found").
        known = {"firebot:chat", "firebot:html", "firebot:run-program",
                 "firebot:runcommand", "firebot:update-counter",
                 "firebot:conditional-effects", "firebot:log-message"}
        used = set()
        for name in ("commands.json", "events.json", "timers.json"):
            used |= {n["type"] for n in walk(read(name))
                     if isinstance(n, dict) and str(n.get("type", "")).startswith("firebot:")
                     and "id" in n and "list" not in n and "conditions" not in n}
        # firebot:custom is a condition type and firebot:permissions a command
        # restriction type; neither is an effect.
        self.assertLessEqual(used - {"firebot:custom", "firebot:permissions"}, known)

    def test_overlay_instances_switched_on_for_stream_1080p(self):
        # Without this Firebot sends the HTML effect untagged and the overlay
        # page ignores it (seen live: "Event is for a different instance").
        settings = read("settings.json")["settings"]
        self.assertIs(settings["useOverlayInstances"], True)
        self.assertEqual(settings["overlayInstances"], ["Stream 1080p"])

    def test_no_secrets(self):
        blob = "".join(p.read_text() for p in SETUP.glob("*.json"))
        self.assertNotRegex(blob, r"(?i)oauth|access_?token|refresh_?token|client_?secret")


class Installer(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "v5"
        self.profile = self.data / "profiles" / "Main"
        (self.profile / "chat").mkdir(parents=True)
        (self.profile / "chat/commands.json").write_text(json.dumps(
            {"customCommands": {"mine": {"id": "mine", "trigger": "!mine", "active": True}}}))
        (self.profile / "auth-twitch.json").write_text('{"streamer": "kept-in-backup"}')
        self.lock = self.tmp / "lock"
        self.dest = self.tmp / "share/rowing-snapshot.py"

    def run_install(self, *extra, confirmed=True, firebot_open=False):
        args = ["--data-dir", str(self.data), "--lock-dir", str(self.lock),
                "--rowing-script-dest", str(self.dest), *extra]
        if confirmed:
            args.append("--confirmed-offline")
        # Runs install.py's main with the process check stubbed, so these tests
        # pass on a computer where Firebot is open; the check itself is covered
        # by test_any_firebot_process_blocks_the_import.
        child = ("import importlib.util, sys\n"
                 "spec = importlib.util.spec_from_file_location('install_child', sys.argv[1])\n"
                 "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
                 f"mod.firebot_running = lambda ps_output=None: {firebot_open}\n"
                 "sys.argv = ['install.py'] + sys.argv[2:]\n"
                 "sys.exit(mod.main())\n")
        return subprocess.run([sys.executable, "-c", child, str(FIREBOT / "install.py"), *args],
                              capture_output=True, text=True)

    def test_refuses_without_offline_confirmation(self):
        out = self.run_install(confirmed=False)
        self.assertEqual(out.returncode, 2)
        self.assertIn("not live", out.stderr + out.stdout)
        self.assertFalse((self.profile / "timers.json").exists())

    def test_refuses_when_lock_is_held(self):
        self.lock.mkdir()
        out = self.run_install()
        self.assertEqual(out.returncode, 2)
        self.assertIn("lock", out.stderr)
        self.assertFalse((self.profile / "timers.json").exists())

    def test_lock_is_taken_before_the_profile_is_read(self):
        (self.profile / "chat/commands.json").write_text("{ not json")
        self.lock.mkdir()
        out = self.run_install()
        self.assertEqual(out.returncode, 2)
        self.assertIn("lock", out.stderr)

    def test_any_firebot_process_blocks_the_import(self):
        # Firebot ignores --fbuser-data-directory as its first argument, so the
        # flag must not make a running instance look harmless.
        installer = load_module("install_mod", "install.py")
        ps = ('/Applications/Firebot.app/Contents/MacOS/Firebot v5 '
              '--fbuser-data-directory=/tmp/elsewhere\n/usr/bin/python3 x.py')
        self.assertTrue(installer.firebot_running(ps))
        self.assertFalse(installer.firebot_running("/usr/bin/python3 x.py"))

    def test_import_refuses_while_firebot_runs(self):
        out = self.run_install(firebot_open=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("Firebot is running", out.stderr)
        self.assertFalse((self.data / "backups").exists())
        self.assertFalse((self.profile / "timers.json").exists())
        self.assertFalse(self.lock.exists())

    def test_backs_up_then_merges_and_releases_lock(self):
        out = self.run_install()
        self.assertEqual(out.returncode, 0, out.stderr)
        backups = list((self.data / "backups").glob("firebot-basics-*/Main"))
        self.assertEqual(len(backups), 1)
        self.assertTrue((backups[0] / "auth-twitch.json").exists())
        cmds = json.loads((self.profile / "chat/commands.json").read_text())["customCommands"]
        self.assertIn("mine", cmds)  # the streamer's own command survives
        self.assertEqual(len(cmds), 9)
        self.assertFalse(self.lock.exists())
        self.assertTrue(self.dest.exists())

    def test_import_writes_the_alert_queue_the_events_name(self):
        self.assertEqual(self.run_install().returncode, 0)
        (queue,) = json.loads((self.profile / "effects/effectqueues.json").read_text()).values()
        events = json.loads((self.profile / "events/events.json").read_text())["mainEvents"]
        self.assertEqual({e["effects"]["queue"] for e in events}, {queue["id"]})

    def test_second_import_changes_nothing_and_keeps_counter_value(self):
        self.run_install()
        counters = self.profile / "counters/counters.json"
        data = json.loads(counters.read_text())
        (cid,) = data
        data[cid]["value"] = 1  # the timer last posted !socials
        del data[cid]["updateEffects"]  # an older import's counter lacked these
        counters.write_text(json.dumps(data))
        events = json.loads((self.profile / "events/events.json").read_text())
        for e in events["mainEvents"]:
            if e["eventId"] == "cheer":
                e["active"] = True  # streamer switched cheers on at Affiliate
        (self.profile / "events/events.json").write_text(json.dumps(events))
        self.assertEqual(self.run_install().returncode, 0)
        after = json.loads(counters.read_text())[cid]
        self.assertEqual(after["value"], 1)
        self.assertEqual(after["updateEffects"]["list"], [])
        events = json.loads((self.profile / "events/events.json").read_text())["mainEvents"]
        self.assertEqual(len(events), 6)
        self.assertTrue(next(e for e in events if e["eventId"] == "cheer")["active"])

    def test_settings_merge_keeps_the_streamers_other_settings(self):
        (self.profile / "settings.json").write_text(json.dumps({
            "settings": {"theme": "PurpleSky", "overlayInstances": ["Other"]},
            "OverlayInstances": ["Stream 1080p"]}))
        self.assertEqual(self.run_install().returncode, 0)
        merged = json.loads((self.profile / "settings.json").read_text())
        self.assertEqual(merged["settings"]["theme"], "PurpleSky")
        self.assertEqual(merged["settings"]["overlayInstances"], ["Other", "Stream 1080p"])
        self.assertIs(merged["settings"]["useOverlayInstances"], True)
        self.assertEqual(merged["OverlayInstances"], ["Stream 1080p"])

    def test_no_chat_copy_has_no_chat_effect(self):
        self.assertEqual(self.run_install("--no-chat").returncode, 0)
        written = "".join(p.read_text() for p in self.profile.rglob("*.json")
                          if p.name != "auth-twitch.json")
        self.assertNotIn("firebot:chat", written)
        self.assertIn("[no-chat]", written)

    def test_rowing_command_points_at_the_installed_script(self):
        self.run_install()
        cmds = json.loads((self.profile / "chat/commands.json").read_text())["customCommands"]
        rowing = next(c for c in cmds.values() if c["trigger"] == "!rowing")
        program = rowing["effects"]["list"][0]
        self.assertEqual(Path(program["programArgs"]).name, "rowing-snapshot.py")
        self.assertNotIn("__HOME__", json.dumps(cmds))

    def test_now_scripts_are_installed_beside_the_rowing_script(self):
        self.run_install()
        self.assertTrue((self.dest.parent / "now-command.py").exists())
        cmds = json.loads((self.profile / "chat/commands.json").read_text())["customCommands"]
        for trigger in ("!now", "!project"):
            command = next(c for c in cmds.values() if c["trigger"] == trigger)
            program = command["effects"]["list"][0]
            self.assertIn("/.local/share/firebot-basics/now-command.py", program["programArgs"])


def serve_once(payload):
    """Minimal WebSocket server: handshake, send one text frame (or stay silent)."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def run():
        conn, _ = server.accept()
        with conn:
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                         b"Connection: Upgrade\r\n\r\n")
            if payload is not None:
                data = json.dumps(payload).encode()
                conn.sendall(bytes([0x81, 126]) + len(data).to_bytes(2, "big") + data)
                conn.recv(1)
            else:
                conn.settimeout(3)
                try:
                    conn.recv(1)
                except socket.timeout:
                    pass
        server.close()

    threading.Thread(target=run, daemon=True).start()
    return server.getsockname()[1]


class RowingSnapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rowing = load_module("rowing_snapshot", "rowing-snapshot.py")

    def say(self, payload):
        port = serve_once(payload)
        return self.rowing.describe(self.rowing.fetch_reading("127.0.0.1", port, 1.0))

    def test_reading_becomes_chat_line(self):
        # Field names and values as the bridge sent them (see scripts/feed-doctor).
        line = self.say({"type": "stats", "connected": True, "elapsed_time_s": 612.0,
                         "distance_m": 2501.0, "split_s_per_500m": 125.3,
                         "stroke_rate": 24, "split": "2:05.3"})
        self.assertEqual(line, "Rowing now: 10:12 rowed, 2,501 m, split 2:05.3 /500m, 24 spm")

    def test_erg_not_linked(self):
        # The bridge keeps the last values when the erg drops (see feed-doctor:
        # "holds old values by design"), so stale numbers must not be reported.
        stale = {"connected": False, "elapsed_time_s": 612.0, "distance_m": 2501.0,
                 "stroke_rate": 24, "split": "2:05.3"}
        self.assertEqual(self.say(stale), self.rowing.NO_SESSION)

    def test_silent_bridge_means_no_session(self):
        self.assertEqual(self.say(None), self.rowing.NO_SESSION)

    def test_unreachable_bridge_prints_a_line_and_exits_zero(self):
        port = socket.socket()
        port.bind(("127.0.0.1", 0))
        free = port.getsockname()[1]
        port.close()
        out = subprocess.run([sys.executable, str(FIREBOT / "rowing-snapshot.py"),
                              "--host", "127.0.0.1", "--port", str(free), "--wait", "1"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertIn("not reachable", out.stdout)


class NowCommand(unittest.TestCase):
    """now-command.py against a stand-in for the control center's /api/now."""

    def setUp(self):
        import http.server
        self.state = {"text": ""}
        state = self.state

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.respond(200, state)

            def do_POST(self):
                text = json.loads(self.rfile.read(int(self.headers["content-length"])))["text"]
                state["text"] = text
                self.respond(200, state)

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/api/now" % self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def run_script(self, *args, url=None):
        out = subprocess.run([sys.executable, str(FIREBOT / "now-command.py"), *args],
                             capture_output=True, text=True,
                             env={"OCC_NOW_URL": url or self.url, "PATH": "/usr/bin"})
        self.assertEqual(out.returncode, 0)
        return out.stdout.strip()

    def test_set_stores_the_decoded_line_and_show_reads_it_back(self):
        self.run_script("set", "fixing%20the%20%22Now%22%20overlay%20%26%20more")
        self.assertEqual(self.state["text"], 'fixing the "Now" overlay & more')
        self.assertEqual(self.run_script("show"), 'Working on: fixing the "Now" overlay & more')

    def test_show_with_nothing_set(self):
        self.assertIn("has not said", self.run_script("show"))

    def test_set_without_text_prints_usage_and_stores_nothing(self):
        self.assertIn("Usage: !now", self.run_script("set"))
        self.assertEqual(self.state["text"], "")

    def test_text_over_80_characters_is_refused_before_sending(self):
        self.assertIn("limit is 80", self.run_script("set", "x" * 81))
        self.assertEqual(self.state["text"], "")

    def test_unreachable_overlay_prints_a_line_and_exits_zero(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        free = sock.getsockname()[1]
        sock.close()
        dead = "http://127.0.0.1:%d/api/now" % free
        self.assertIn("not reachable", self.run_script("show", url=dead))
        self.assertIn("not reachable", self.run_script("set", "hello", url=dead))


if __name__ == "__main__":
    unittest.main()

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
import uuid
from pathlib import Path

FIREBOT = Path(__file__).resolve().parents[1]
SETUP = FIREBOT / "setup"


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, FIREBOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OBS_PASSWORD = "-".join(["stand-in", uuid.uuid4().hex])


def read(name):
    return json.loads((SETUP / name).read_text())


def alert_events():
    """The overlay alerts: every event except the co-working reset."""
    return [e for e in read("events.json")["mainEvents"] if e["eventId"] != "stream-online"]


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
                                    "!rowing", "!voice", "!timer", "!task", "!done",
                                    "!drop", "!mytask", "!clear",
                                    "!cam", "!code", "!chat", "!goal", "!now", "!project", "!marker"})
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
                 "userDisplayName", "username", "chatUserColor", "currency",
                 "customVariable", "obsIsConnected", "obsSceneName", "presetListArg",
                 "userId"}
        used = set()
        for name in ("commands.json", "events.json", "timers.json", "presets.json"):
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
        for name in ("commands.json", "events.json", "timers.json", "presets.json"):
            found |= set(re.findall(r"https?://[^\s\"'<>|]+", (SETUP / name).read_text()))
        # The control center's API is on this machine, not a link for chat.
        found = {u for u in found if not u.startswith("http://localhost:7400/api/cowork")}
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
        active = {e["eventId"]: e["active"] for e in alert_events()}
        self.assertEqual(active, {
            "follow": True, "raid": True, "sub": False,
            "community-subs-gifted": False, "subs-gifted": False, "cheer": False})

    def test_alerts_target_the_stream_1080p_overlay(self):
        for event in alert_events():
            (effect,) = event["effects"]["list"]
            self.assertEqual(effect["type"], "firebot:html")
            self.assertEqual(effect["overlayInstance"], "Stream 1080p")

    def test_every_alert_waits_its_turn_in_one_queue_that_outlasts_the_banner(self):
        # Alerts share one screen spot; Firebot runs a list through a queue
        # only when the list names a queue that exists (effect-runner.js).
        (queue,) = read("effectqueues.json").values()
        self.assertEqual(queue["mode"], "custom")  # lists set their own hold time
        events = alert_events()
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
                 "firebot:conditional-effects", "firebot:log-message",
                 "firebot:run-effect-list", "firebot:customvariable",
                 "firebot:create-stream-marker",
                 "firebot:http-request", "ebiggz:obs-change-scene",
                 "firebot:stop-effect-execution", "firebot:currency"}
        used = set()
        for name in ("commands.json", "events.json", "timers.json", "presets.json"):
            used |= {n["type"] for n in walk(read(name))
                     if isinstance(n, dict)
                     and str(n.get("type", "")).startswith(("firebot:", "ebiggz:"))
                     and "id" in n and "list" not in n and "conditions" not in n}
        # firebot:custom and firebot:viewerroles are condition types and
        # firebot:permissions a restriction type; none is an effect.
        self.assertLessEqual(
            used - {"firebot:custom", "firebot:permissions", "firebot:viewerroles"}, known)

    def cowork_calls(self):
        """Every (command key, method, url) the co-working commands send to the control center."""
        commands = read("commands.json")["customCommands"].values()
        calls = {}
        for command in commands:
            urls = [n["url"] for n in walk(command)
                    if isinstance(n, dict) and n.get("type") == "firebot:http-request"]
            if urls:
                calls[command["name"]] = (command, urls)
        return calls

    def test_cowork_commands_call_the_control_center_api(self):
        # Intent: Firebot HTTP Request effects drive /api/cowork for !timer,
        # !task, !done, !drop, !mytask and !clear.
        calls = self.cowork_calls()
        self.assertEqual(set(calls), {"timer", "task", "done", "drop", "mytask", "clear"})
        want = {"task": ["action=task"], "done": ["action=done"], "drop": ["action=drop"],
                "mytask": ["action=mytask"], "clear": ["action=clear"],
                "timer": ["action=start", "action=pause", "action=stop"]}
        for key, (command, urls) in calls.items():
            self.assertEqual(command["trigger"], "!" + key)
            self.assertEqual(len(urls), len(want[key]))
            for url, action in zip(urls, want[key]):
                self.assertTrue(url.startswith("http://localhost:7400/api/cowork?"), url)
                self.assertIn(action, url)
                self.assertIn("format=text", url)

    def test_cowork_viewer_text_is_url_encoded_not_pasted_into_json(self):
        (command, urls), = [v for k, v in self.cowork_calls().items() if k == "task"]
        self.assertIn("text=$encodeForUrl[$arg[all]]", urls[0])
        # Intent: usernames show in their chat colors; the # must be encoded.
        self.assertIn("color=$encodeForUrl[$chatUserColor]", urls[0])
        self.assertIn("user=$encodeForUrl[$username]", urls[0])
        for n in walk(command):
            if isinstance(n, dict) and n.get("type") == "firebot:http-request":
                self.assertEqual(n["body"], "")

    def test_only_mods_and_the_streamer_can_run_timer_and_clear(self):
        commands = {c["name"]: c for c in read("commands.json")["customCommands"].values()}
        for key in ("timer", "clear"):
            (restriction,) = commands[key]["restrictionData"]["restrictions"]
            self.assertEqual(restriction["type"], "firebot:permissions")
            self.assertEqual(sorted(restriction["roleIds"]), ["broadcaster", "mod"])
        for key in ("task", "done", "drop", "mytask"):
            self.assertEqual(commands[key]["restrictionData"]["restrictions"], [])

    def test_task_list_is_cleared_when_the_stream_goes_online(self):
        (event,) = [e for e in read("events.json")["mainEvents"]
                    if e["eventId"] == "stream-online"]
        self.assertTrue(event["active"])
        urls = [n["url"] for n in walk(event) if isinstance(n, dict) and "url" in n]
        self.assertEqual(len(urls), 1)
        self.assertIn("action=reset", urls[0])

    def mark_preset(self):
        return next(p for p in read("presets.json").values() if p["name"] == "Mark moment")

    def test_mark_moment_preset_makes_the_chapter_then_the_twitch_marker(self):
        # Task goal: one action marks Twitch and the local recording.
        preset = self.mark_preset()
        self.assertEqual(preset["args"], [{"name": "note"}])
        first, second = preset["effects"]["list"]
        self.assertEqual(first["type"], "firebot:run-program")
        self.assertIn("obs-chapter.py", first["programArgs"])
        self.assertIn("--note-urlencoded=$encodeForUrl[$presetListArg[note]]",
                      first["programArgs"])
        self.assertEqual(second["type"], "firebot:create-stream-marker")
        self.assertEqual(second["description"], "$presetListArg[note]")

    def test_marker_command_runs_the_preset_for_broadcaster_and_mods_only(self):
        cmds = read("commands.json")["customCommands"].values()
        marker = next(c for c in cmds if c["trigger"] == "!marker")
        (run,) = marker["effects"]["list"]
        self.assertEqual((run["type"], run["listType"], run["presetListId"]),
                         ("firebot:run-effect-list", "preset", self.mark_preset()["id"]))
        self.assertEqual(run["presetListArgs"], {"note": "$arg[all]"})
        (restriction,) = marker["restrictionData"]["restrictions"]
        self.assertEqual(restriction["type"], "firebot:permissions")
        self.assertEqual(sorted(restriction["roleIds"]), ["broadcaster", "mod"])
        listing = next(c for c in read("commands.json")["customCommands"].values()
                       if c["trigger"] == "!commands")["effects"]["list"][0]["message"]
        self.assertNotIn("!marker", listing)

    def test_every_variable_is_one_firebot_registers(self):
        # An unknown variable makes Firebot skip replacement and send the text as
        # typed, so a misspelt name would reach OBS and Twitch literally. Names
        # come from src/backend/variables/builtin and
        # src/backend/streaming-platforms/twitch/variables of Firebot 5.66.7.
        known = {"userDisplayName", "encodeForHtml", "encodeForUrl", "raidViewerCount",
                 "giftCount", "giftReceiverUsername", "cheerBitsAmount", "counter",
                 "effectOutput", "presetListArg", "arg"}
        used = set()
        for path in SETUP.glob("*.json"):
            used |= set(re.findall(r"\$([A-Za-z]+)", path.read_text()))
        self.assertLessEqual(used, known)

    def test_overlay_instances_switched_on_for_stream_1080p(self):
        # Without this Firebot sends the HTML effect untagged and the overlay
        # page ignores it (seen live: "Event is for a different instance").
        settings = read("settings.json")["settings"]
        self.assertIs(settings["useOverlayInstances"], True)
        self.assertEqual(settings["overlayInstances"], ["Stream 1080p"])

    def test_no_secrets(self):
        blob = "".join(p.read_text() for p in SETUP.glob("*.json"))
        self.assertNotRegex(blob, r"(?i)oauth|access_?token|refresh_?token|client_?secret")


def run_conditions(conditions, values):
    """Firebot's "firebot:custom" condition (custom.js) for the comparisons the
    chat-control presets use, with $variables taken from `values`."""
    values = {"$obsIsConnected": "true", **values}

    def fill(text):
        for name, value in values.items():
            text = text.replace(name, value)
        return text

    for c in conditions:
        left, right = fill(c["leftSideValue"]), fill(c["rightSideValue"])
        kind = c["comparisonType"]
        if kind in ("is greater than or equal to", "is less than or equal to", "is"):
            try:
                left, right = float(left), float(right)
            except ValueError:
                pass  # custom.js compares the text then, and so does this
        if kind == "matches regex":
            ok = re.search(right, left, re.I) is not None
        elif kind == "does not match regex":
            ok = re.search(right, left, re.I) is None
        elif kind == "does not contain (case-insensitive)":
            ok = right.lower() not in left.lower()
        elif kind == "is greater than or equal to":
            ok = isinstance(left, float) and left >= right
        elif kind == "is less than or equal to":
            ok = isinstance(left, float) and left <= right
        elif kind == "is":
            ok = left == right
        else:
            raise AssertionError("comparison not modelled: " + kind)
        if not ok:
            return False
    return True


def first_conditions(preset):
    (effect,) = preset["effects"]["list"]
    (branch,) = effect["ifs"]
    return branch["conditionData"]["conditions"], branch["effectData"]["list"]


class ChatControl(unittest.TestCase):
    # Scene names and the guard words are typed from the captain's words and
    # the MacBook's OBS scene collection, not read back from the generator.
    GUARDED_SCENES = ["[1080p] Screen + Side (Private)", "[1080p] Screen + Side (Muted)",
                      "[1080p] Screen + Side (Private, No Cam)", "[1080p] Starting Soon",
                      "[1080p] Stream Ending", "[1080p] Displayd UI", "private", "Unknown", ""]
    SAFE_SCENES = ["[1080p] Chat + Cam", "[1080p] Screen Share", "[1080p] Screen + Side",
                   "[1080p] Webcam", "[UW1440] Ultrawide Rec"]

    def preset(self, name):
        return next(p for p in read("presets.json").values() if p["name"] == name)

    def command(self, trigger):
        return next(c for c in read("commands.json")["customCommands"].values()
                    if c["trigger"] == trigger)

    def test_each_command_runs_the_preset_for_its_scene(self):
        scenes = {"!cam": "[1080p] Chat + Cam", "!code": "[1080p] Screen Share",
                  "!chat": "[1080p] Screen + Side"}
        presets = {p["id"]: p["name"] for p in read("presets.json").values()}
        for trigger, scene in scenes.items():
            (runs,) = [n for n in walk(self.command(trigger))
                       if isinstance(n, dict) and n.get("type") == "firebot:run-effect-list"]
            self.assertEqual(presets[runs["presetListId"]], "Chat control: switch scene")
            self.assertEqual(runs["presetListArgs"]["sceneName"], scene)

    def test_guard_refuses_from_every_guarded_scene_in_both_presets(self):
        for name, args in (("Chat control: switch scene",
                            {"$presetListArg[sceneName]": "[1080p] Chat + Cam"}),
                           ("Chat control: set rowing goal",
                            {"$presetListArg[metres]": "5000"})):
            preset = self.preset(name)
            conditions, _ = first_conditions(preset)
            for scene in self.GUARDED_SCENES:
                self.assertFalse(run_conditions(conditions, {"$obsSceneName": scene, **args}),
                                 "%s ran from %r" % (name, scene))
            for scene in self.SAFE_SCENES:
                self.assertTrue(run_conditions(conditions, {"$obsSceneName": scene, **args}),
                                "%s refused from %r" % (name, scene))

    def test_an_unreadable_scene_name_fails_closed(self):
        # Firebot skips a condition that throws and a failed variable lookup
        # leaves "$obsSceneName" as text, so that text must itself refuse.
        conditions, _ = first_conditions(self.preset("Chat control: switch scene"))
        self.assertFalse(run_conditions(conditions, {
            "$presetListArg[sceneName]": "[1080p] Chat + Cam"}))

    def test_nothing_runs_while_obs_is_disconnected(self):
        # Firebot keeps the last scene name after OBS goes away, so a safe-looking
        # name is not proof OBS is there; !goal could otherwise still act.
        for name, args in (("Chat control: switch scene",
                            {"$presetListArg[sceneName]": "[1080p] Chat + Cam"}),
                           ("Chat control: set rowing goal",
                            {"$presetListArg[metres]": "5000"})):
            conditions, _ = first_conditions(self.preset(name))
            self.assertFalse(run_conditions(conditions, {
                "$obsSceneName": "[1080p] Screen Share", "$obsIsConnected": "false", **args}), name)

    def test_scene_preset_only_switches_to_the_three_chat_scenes(self):
        conditions, effects = first_conditions(self.preset("Chat control: switch scene"))
        for scene in ("[1080p] Screen + Side (Private)", "[1080p] Starting Soon",
                      "[1080p] Screen + Side (Muted)", "[1080p] Chat + Cam extra", ""):
            self.assertFalse(run_conditions(conditions, {
                "$obsSceneName": "[1080p] Screen Share",
                "$presetListArg[sceneName]": scene}), scene)
        change = next(e for e in effects if e["type"] == "ebiggz:obs-change-scene")
        self.assertEqual(change["sceneName"], "$presetListArg[sceneName]")

    def test_goal_accepts_1000_to_10000_whole_metres_only(self):
        _, inner = first_conditions(self.preset("Chat control: set rowing goal"))
        (valid_if,) = [e for e in inner if e["type"] == "firebot:conditional-effects"]
        conditions = valid_if["ifs"][0]["conditionData"]["conditions"]
        for metres in ("1000", "5000", "10000", "9999"):
            self.assertTrue(run_conditions(conditions, {"$presetListArg[metres]": metres}), metres)
        for metres in ("500", "999", "10001", "20000", "0", "-5000", "5000.5", "1e4",
                       "05000", "5000m", "abc", "", "null"):
            self.assertFalse(run_conditions(conditions, {"$presetListArg[metres]": metres}),
                             metres)

    def test_goal_sends_only_the_target_distance_to_the_bridge(self):
        preset = self.preset("Chat control: set rowing goal")
        (put,) = [n for n in walk(preset) if isinstance(n, dict)
                  and n.get("type") == "firebot:http-request"]
        self.assertEqual(put["method"], "PUT")
        self.assertEqual(put["url"], "__BRIDGE_URL__/api/options")
        self.assertEqual(json.loads(put["body"].replace("$presetListArg[metres]", "5000")),
                         {"targets": {"distance_m": 5000}})
        (run,) = [n for n in walk(self.command("!goal")) if isinstance(n, dict)
                  and n.get("type") == "firebot:run-effect-list"]
        self.assertEqual(run["presetListArgs"]["metres"], "$arg[0]")

    def gates(self, trigger):
        """The command's nested any-of gates, outermost first."""
        gates, node = [], self.command(trigger)["effects"]["list"][0]
        while node["type"] == "firebot:conditional-effects":
            branch = node["ifs"][0]
            self.assertEqual(branch["conditionData"]["mode"], "inclusive")  # any one passes
            gates.append(branch["conditionData"]["conditions"])
            node = branch["effectData"]["list"][0]
        return gates, node

    def test_one_shared_two_minute_cooldown_that_mods_and_streamer_skip(self):
        for trigger in ("!cam", "!code", "!chat", "!goal"):
            cmd = self.command(trigger)
            self.assertEqual(cmd["cooldown"], {"global": 0, "user": 0})  # no per-command ones
            (cooldown_gate, _), _ = self.gates(trigger)
            roles = {c["rightSideValue"] for c in cooldown_gate
                     if c["type"] == "firebot:viewerroles"}
            self.assertEqual(roles, {"broadcaster", "mod"})
            (free,) = [c for c in cooldown_gate if c["type"] == "firebot:custom"]
            self.assertTrue(free["leftSideValue"].startswith("$customVariable[chatControlCooldown"))
        stamps = [n for preset in read("presets.json").values() for n in walk(preset)
                  if isinstance(n, dict) and n.get("type") == "firebot:customvariable"
                  and n["name"] == "chatControlCooldown"]
        self.assertEqual({s["ttl"] for s in stamps}, {120})

    def test_viewers_pay_in_stream_points_and_streamer_and_mods_do_not(self):
        # The captain's OBS-22 answer: Firebot points viewers earn by watching.
        (currency,) = read("currency.json").values()
        self.assertEqual((currency["name"], currency["active"]), ("Stream Points", True))
        self.assertGreater(currency["payout"], 0)
        prices = {"!cam": 50, "!code": 50, "!chat": 50, "!goal": 100}
        for trigger, price in prices.items():
            gates, run = self.gates(trigger)
            funds = [c for c in gates[1] if c["type"] == "firebot:custom"]
            self.assertEqual([(c["leftSideValue"], c["comparisonType"], c["rightSideValue"])
                              for c in funds],
                             [("$currency[Stream Points, $username]",
                               "is greater than or equal to", str(price))])
            self.assertEqual({c["rightSideValue"] for c in gates[1]
                              if c["type"] == "firebot:viewerroles"}, {"broadcaster", "mod"})
            self.assertEqual(run["presetListArgs"]["cost"], str(price))

    def test_points_are_taken_only_after_the_call_went_through_and_never_from_mods(self):
        for preset in (p for p in read("presets.json").values()
                       if p["name"].startswith("Chat control:")):
            charges = [n for n in walk(preset) if isinstance(n, dict)
                       and n.get("type") == "firebot:currency"]
            (charge,) = charges
            self.assertEqual((charge["action"], charge["target"], charge["amount"]),
                             ("Remove", "individual", "$presetListArg[cost]"))
            self.assertEqual(charge["currency"], "__CURRENCY_ID__")
            holder = next(n for n in walk(preset) if isinstance(n, dict)
                          and n.get("type") == "firebot:conditional-effects"
                          and charge in n["ifs"][0]["effectData"]["list"])
            conds = holder["ifs"][0]["conditionData"]["conditions"]
            self.assertEqual({c["rightSideValue"] for c in conds
                              if c["comparisonType"] == "doesn't have role"},
                             {"broadcaster", "mod"})
            self.assertEqual(holder["ifs"][0]["conditionData"]["mode"], "exclusive")

    def test_a_failed_bridge_call_changes_nothing_and_says_so(self):
        goal = self.preset("Chat control: set rowing goal")
        (put,) = [n for n in walk(goal) if isinstance(n, dict)
                  and n.get("type") == "firebot:http-request"]
        self.assertIs(put["options"]["runEffectsOnError"], True)
        on_error = put["errorEffects"]["list"]
        self.assertEqual([e["type"] for e in on_error],
                         ["firebot:chat", "firebot:stop-effect-execution"])
        self.assertIs(on_error[1]["bubbleStop"], True)
        # Everything that follows a good call sits after the request in its list.
        holder = next(n for n in walk(goal) if isinstance(n, dict)
                      and "list" in n and put in n["list"])
        after = [e["type"] for e in holder["list"][holder["list"].index(put) + 1:]]
        self.assertEqual(after, ["firebot:conditional-effects", "firebot:conditional-effects",
                                 "firebot:chat"])

    def test_the_refusal_line_is_throttled_per_viewer(self):
        goal = self.preset("Chat control: set rowing goal")
        refusal = next(n for n in walk(goal) if isinstance(n, dict) and n.get("type") == "firebot:chat"
                       and "Pick a rowing goal" in n["message"])
        gate = next(n for n in walk(goal) if isinstance(n, dict)
                    and n.get("type") == "firebot:conditional-effects"
                    and refusal in n["ifs"][0]["effectData"]["list"])
        (cond,) = gate["ifs"][0]["conditionData"]["conditions"]
        self.assertIn("$userId", cond["leftSideValue"])
        (stamp,) = [e for e in gate["ifs"][0]["effectData"]["list"]
                    if e["type"] == "firebot:customvariable"]
        self.assertEqual((stamp["name"], stamp["ttl"]), ("chatControlRefused-$userId", 30))

    def test_commands_are_listed_in_chat(self):
        listing = next(c for c in read("commands.json")["customCommands"].values()
                       if c["trigger"] == "!commands")["effects"]["list"][0]["message"]
        # A viewer short of points gets no reply, so this line is where they
        # learn the price and where to see their balance.
        for text in ("!cam (50)", "!code (50)", "!chat (50)", "!goal (100)", "!stream-points"):
            self.assertIn(text, listing)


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
        self.chapter_dest = self.tmp / "share/obs-chapter.py"
        self.obs_config = self.tmp / "obs-websocket.json"
        self.obs_config.write_text(json.dumps({
            "server_enabled": True, "auth_required": True, "server_port": 4466,
            "server_password": OBS_PASSWORD}))

    def run_install(self, *extra, confirmed=True, firebot_open=False):
        args = ["--data-dir", str(self.data), "--lock-dir", str(self.lock),
                "--rowing-script-dest", str(self.dest),
                "--chapter-script-dest", str(self.chapter_dest),
                "--obs-config", str(self.obs_config), *extra]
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
        self.assertEqual(len(cmds), 20)
        self.assertFalse(self.lock.exists())
        self.assertTrue(self.dest.exists())
        self.assertTrue(self.chapter_dest.exists())

    def test_import_writes_the_alert_queue_the_events_name(self):
        self.assertEqual(self.run_install().returncode, 0)
        (queue,) = json.loads((self.profile / "effects/effectqueues.json").read_text()).values()
        events = json.loads((self.profile / "events/events.json").read_text())["mainEvents"]
        alerts = [e for e in events if e["eventId"] != "stream-online"]
        self.assertEqual({e["effects"]["queue"] for e in alerts}, {queue["id"]})

    def test_import_writes_the_preset_where_firebot_reads_presets(self):
        self.assertEqual(self.run_install().returncode, 0)
        presets = json.loads(
            (self.profile / "effects/preset-effect-lists.json").read_text())
        (preset,) = [p for p in presets.values() if p["name"] == "Mark moment"]
        written = (self.profile / "chat/commands.json").read_text()
        self.assertIn(preset["id"], written)
        self.assertNotIn("__HOME__", json.dumps(preset))
        self.assertIn(str(Path.home()), json.dumps(preset))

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
        self.assertEqual(len(events), 7)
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

    def test_obs_password_goes_only_into_the_integration_settings(self):
        out = self.run_install()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn(OBS_PASSWORD, out.stdout + out.stderr)
        integrations = self.profile / "integrations.json"
        saved = json.loads(integrations.read_text())["OBS"]
        self.assertEqual(saved["userSettings"]["websocketSettings"], {
            "ipAddress": "127.0.0.1", "port": 4466, "password": OBS_PASSWORD})
        self.assertIs(saved["linked"], True)
        self.assertEqual(integrations.stat().st_mode & 0o777, 0o600)
        for path in self.tmp.rglob("*"):
            if path.is_file() and path not in (integrations, self.obs_config):
                self.assertNotIn(OBS_PASSWORD, path.read_text(errors="ignore"), str(path))

    def test_obs_settings_merge_keeps_other_integrations(self):
        (self.profile / "integrations.json").write_text(json.dumps(
            {"streamlabs": {"linked": True}, "OBS": {"userSettings": {"misc": {"logging": True}}}}))
        self.assertEqual(self.run_install().returncode, 0)
        saved = json.loads((self.profile / "integrations.json").read_text())
        self.assertEqual(saved["streamlabs"], {"linked": True})
        self.assertEqual(saved["OBS"]["userSettings"]["misc"], {"logging": False})

    def test_refuses_when_obs_has_no_usable_websocket_password(self):
        for config in ({"server_enabled": True, "auth_required": False, "server_password": ""},
                       {"server_enabled": False, "auth_required": True, "server_password": "x"}):
            self.obs_config.write_text(json.dumps(config))
            out = self.run_install()
            self.assertEqual(out.returncode, 2)
            self.assertFalse((self.data / "backups").exists())
            self.assertFalse((self.profile / "integrations.json").exists())
        self.obs_config.unlink()
        self.assertEqual(self.run_install().returncode, 2)

    def test_no_obs_leaves_the_integration_alone(self):
        self.obs_config.unlink()
        self.assertEqual(self.run_install("--no-obs").returncode, 0)
        self.assertFalse((self.profile / "integrations.json").exists())

    def test_currency_is_added_and_commands_charge_it(self):
        self.assertEqual(self.run_install().returncode, 0)
        (currency,) = json.loads((self.profile / "currency/currency.json").read_text()).values()
        presets = (self.profile / "effects/preset-effect-lists.json").read_text()
        self.assertIn('"currency": "%s"' % currency["id"], presets)
        self.assertNotIn("__CURRENCY_ID__", presets)

    def test_an_existing_currency_of_that_name_is_reused_not_duplicated(self):
        (self.profile / "currency").mkdir()
        (self.profile / "currency/currency.json").write_text(json.dumps({
            "theirs": {"id": "theirs", "name": "Stream Points", "payout": 3}}))
        self.assertEqual(self.run_install().returncode, 0)
        currencies = json.loads((self.profile / "currency/currency.json").read_text())
        self.assertEqual(list(currencies), ["theirs"])
        self.assertEqual(currencies["theirs"]["payout"], 3)
        self.assertIn('"currency": "theirs"',
                      (self.profile / "effects/preset-effect-lists.json").read_text())

    def test_goal_preset_targets_the_bridge_given(self):
        self.assertEqual(self.run_install("--bridge-url", "http://127.0.0.1:9/").returncode, 0)
        presets = (self.profile / "effects/preset-effect-lists.json").read_text()
        self.assertIn("http://127.0.0.1:9/api/options", presets)
        self.assertNotIn("__BRIDGE_URL__", presets)
        self.run_install()
        self.assertIn("http://mini1.hippo-tilapia.ts.net:8765/api/options",
                      (self.profile / "effects/preset-effect-lists.json").read_text())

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

#!/usr/bin/env python3
"""Generate the Firebot setup files in firebot/setup/ (stdlib only).

The JSON files are the importable product; this script is their source so
the alert markup, command text and ids live in one readable place.

  python3 firebot/build-setup.py            # rewrite firebot/setup/*.json
  python3 firebot/build-setup.py --check    # exit 1 if the files are stale

Ids are uuid5 of a fixed namespace, so re-running never changes them and
install.py can update an earlier import in place instead of duplicating it.
"""

import argparse
import json
import re
import sys
import uuid
from pathlib import Path

SETUP_DIR = Path(__file__).resolve().parent / "setup"
NAMESPACE = uuid.UUID("5d3c2b1a-0f4e-4a6b-9c8d-7e6f5a4b3c2d")
OVERLAY_INSTANCE = "Stream 1080p"

# Taken from the Twitch channel's About panels. Any link not found there is
# left out rather than guessed: the channel shows no Discord invite and no
# YouTube link, so !discord ships inactive and carries no URL.
LINKS = {
    "Website": "https://trilliumsmith.com/",
    "Bluesky": "https://bsky.app/profile/trillium.is",
    "LinkedIn": "https://www.linkedin.com/in/trilliumsmith/",
}

# install.py swaps this for the real home folder: Run Program does not expand ~.
HOME_TOKEN = "__HOME__"
ROWING_PROGRAM = "/usr/bin/python3"
ROWING_SCRIPT = HOME_TOKEN + "/.local/share/firebot-basics/rowing-snapshot.py"
NOW_SCRIPT = HOME_TOKEN + "/.local/share/firebot-basics/now-command.py"
CHAPTER_SCRIPT = HOME_TOKEN + "/.local/share/firebot-basics/obs-chapter.py"
MARK_PRESET_NAME = "Mark moment"

# The control center's co-working API, on the same MacBook as Firebot.
COWORK_URL = "http://localhost:7400/api/cowork"

# install.py swaps this for the bridge's address (--bridge-url) so a test can
# point the goal preset at a bridge on this machine.
BRIDGE_TOKEN = "__BRIDGE_URL__"

# Scenes a viewer may switch to, as named in the live OBS scene collection.
CHAT_SCENES = {
    "cam": "[1080p] Chat + Cam",
    "code": "[1080p] Screen Share",
    "chat": "[1080p] Screen + Side",
}
# While the current scene's name contains any of these (case-insensitive),
# chat control does nothing at all.
GUARDED_SCENE_WORDS = ["Private", "Muted", "Starting Soon", "Stream Ending", "Displayd"]
GOAL_MIN_M, GOAL_MAX_M = 1000, 10000
CONTROL_COOLDOWN_SECONDS = 120
CONTROL_COOLDOWN_VARIABLE = "chatControlCooldown"
CONTROL_ROLES = ["broadcaster", "mod"]

# Viewers pay for chat control with a Firebot currency they earn by watching
# (the captain's pick on the OBS-22 plan). Earn rate: PAYOUT points every
# INTERVAL minutes while the channel is live. The streamer and mods pay
# nothing. Rewards run the presets without a cost.
CURRENCY_NAME = "Stream Points"
CURRENCY_ID_TOKEN = "__CURRENCY_ID__"
CURRENCY_INTERVAL_MINUTES = 5
CURRENCY_PAYOUT = 10
COST_SCENE = 50
COST_GOAL = 100
REFUSAL_THROTTLE_SECONDS = 30

ROTATION_COUNTER = "firebotBasicsTimerRotation"
TIMER_INTERVAL_SECONDS = 20 * 60
TIMER_REQUIRED_CHAT_LINES = 10


def uid(name):
    return str(uuid.uuid5(NAMESPACE, name))


def effect_list(name, effects):
    return {"id": uid("list:" + name), "list": effects}


def chat(name, message):
    return {
        "id": uid("chat:" + name),
        "type": "firebot:chat",
        "active": True,
        "message": message,
        "chatter": "Streamer",
        "me": False,
        "sendAsReply": False,
    }


def alert_html(css_class, kicker, accent, headline, detail):
    detail_html = (
        '<div style="font-size:30px;color:#cfd2dc;margin-top:6px">%s</div>' % detail
        if detail else ""
    )
    return (
        '<div class="%s" style="position:absolute;left:380px;top:40px;width:1160px;'
        "min-height:130px;box-sizing:border-box;padding:18px 44px;"
        "background:rgba(18,18,28,.92);border:4px solid %s;border-radius:22px;"
        "box-shadow:0 8px 30px rgba(0,0,0,.5);color:#fff;"
        "font-family:-apple-system,'Helvetica Neue',Arial,sans-serif\">"
        '<div style="font-size:26px;font-weight:700;letter-spacing:6px;color:%s">%s</div>'
        '<div style="font-size:56px;font-weight:800;line-height:1.15">%s</div>'
        "%s</div>"
    ) % (css_class, accent, accent, kicker, headline, detail_html)


def alert_effect(name, kicker, accent, headline, detail):
    css_class = "fbb-alert-" + name
    return {
        "id": uid("alert-effect:" + name),
        "type": "firebot:html",
        "active": True,
        "html": alert_html(css_class, kicker, accent, headline, detail),
        "length": 8,
        "removal": css_class,
        "enterAnimation": "fadeInDown",
        "enterDuration": "1",
        "inbetweenAnimation": "none",
        "inbetweenDelay": "",
        "inbetweenDuration": "",
        "inbetweenRepeat": "",
        "exitAnimation": "fadeOutUp",
        "exitDuration": "1",
        "overlayInstance": OVERLAY_INSTANCE,
    }


def display_name(variable="$userDisplayName"):
    # Twitch display names can hold characters that are unsafe in HTML.
    return "$encodeForHtml[%s]" % variable


# (event id, active, alert name, kicker, accent, headline, detail). Sub, gift
# and cheer events are built but inactive: the channel is not a Twitch
# Affiliate yet, so Twitch never sends them. Switch them on in Firebot's
# Events tab at Affiliate: install.py keeps the profile's `active` on later
# imports, so changing it here only affects a first import.
ALERTS = [
    ("follow", True, "follow", "NEW FOLLOWER", "#4cc9f0",
     display_name(), "Thanks for following!"),
    ("raid", True, "raid", "INCOMING RAID", "#f72585",
     display_name(), "raiding with $raidViewerCount viewers"),
    ("sub", False, "sub", "NEW SUBSCRIBER", "#b388ff",
     display_name(), "Thanks for subscribing!"),
    ("community-subs-gifted", False, "gift-community", "GIFT SUBS", "#ffb703",
     display_name(), "gifted $giftCount subs to the community"),
    ("subs-gifted", False, "gift-single", "GIFT SUB", "#ffb703",
     display_name(), "gifted a sub to " + display_name("$giftReceiverUsername")),
    ("cheer", False, "cheer", "CHEER", "#06d6a0",
     display_name(), "cheered $cheerBitsAmount bits"),
]


# Banners share one spot, so every alert runs through this queue: each waits
# its turn and shows in full. "custom" mode makes each list say how long the
# queue holds before the next one: 8 s on screen plus 1 s fade in and out.
ALERT_QUEUE_ID = uid("effect-queue:alerts")
ALERT_SLOT_SECONDS = 10


def build_effect_queues():
    return {ALERT_QUEUE_ID: {
        "id": ALERT_QUEUE_ID,
        "name": "Stream alerts",
        "mode": "custom",
        "active": True,
        "runEffectsImmediatelyWhenPaused": False,
        "sortTags": [],
    }}


def build_events():
    events = []
    for event_id, active, name, kicker, accent, headline, detail in ALERTS:
        events.append({
            "id": uid("event:" + name),
            "name": "Alert: " + kicker.title(),
            "active": active,
            "sourceId": "twitch",
            "eventId": event_id,
            "effects": {
                **effect_list("event:" + name,
                              [alert_effect(name, kicker, accent, headline, detail)]),
                "queue": ALERT_QUEUE_ID,
                "queueDuration": ALERT_SLOT_SECONDS,
                # A raid is the alert that matters most: it goes ahead of
                # waiting follows.
                "queuePriority": "high" if name == "raid" else "none",
            },
        })
    events.append({
        "id": uid("event:cowork-reset"),
        "name": "Co-working: clear the task list at stream start",
        "active": True,
        "sourceId": "twitch",
        "eventId": "stream-online",
        "effects": effect_list("event:cowork-reset", cowork_effects(
            "reset", "action=reset", reply=False)),
    })
    return {"mainEvents": events}


BROADCASTER_ONLY = {
    "id": uid("restriction:broadcaster"),
    "type": "firebot:permissions",
    "mode": "roles",
    "roleIds": ["broadcaster"],
}


def custom_command(key, trigger, description, effects, active=True,
                   user_cooldown=30, global_cooldown=10, restriction=None):
    return {
        "id": uid("command:" + key),
        "name": key,
        "type": "custom",
        "active": active,
        "trigger": trigger,
        "description": description,
        "autoDeleteTrigger": False,
        "scanWholeMessage": False,
        "treatQuotedTextAsSingleArg": False,
        "ignoreBot": True,
        "ignoreStreamer": False,
        "ignoreWhispers": True,
        "cooldown": {"global": global_cooldown, "user": user_cooldown},
        "effects": effect_list("command:" + key, effects),
        "restrictionData": {"restrictions": [restriction] if restriction else [],
                            "mode": "all"},
        "aliases": [],
        "subCommands": [],
        "sortTags": [],
        "count": 0,
    }


def cowork_effects(key, query, reply=True):
    """HTTP Request to /api/cowork, then the API's one-line answer in chat.

    Viewer text goes in the query string through $encodeForUrl: a quote in a
    chat message would break a JSON body.
    """
    request = {
        "id": uid("effect:cowork-" + key),
        "type": "firebot:http-request",
        "active": True,
        "url": "%s?%s&format=text" % (COWORK_URL, query),
        "method": "POST",
        "body": "",
        "headers": [],
        "options": {"timeout": 5000},
    }
    return [request, chat("cowork-" + key, "$effectOutput[httpResponse]")] if reply else [request]


VIEWER = "user=$encodeForUrl[$username]&name=$encodeForUrl[$userDisplayName]"
MODS_ONLY = {"restrictions": [{
    "id": uid("restriction:mods"),
    "type": "firebot:permissions",
    "mode": "roles",
    "roleIds": ["broadcaster", "mod"],
}], "mode": "all"}


def cowork_commands():
    """!timer and !clear are for the streamer and mods; the task commands are for everyone."""
    timer = custom_command(
        "timer", "!timer", "Co-working timer: !timer start, pause or stop (mods)",
        [{
            "id": uid("effect:cowork-timer"),
            "type": "firebot:conditional-effects",
            "active": True,
            "ifs": [
                {
                    "id": uid("if:timer-" + arg),
                    "conditionData": {"mode": "all", "conditions": [{
                        "id": uid("cond:timer-" + arg),
                        "type": "firebot:custom",
                        "leftSideValue": "$arg[0]",
                        "comparisonType": "is",
                        "rightSideValue": arg,
                    }]},
                    "effectData": effect_list(
                        "timer-" + arg, cowork_effects("timer-" + arg, "action=" + arg)),
                }
                for arg in ("start", "pause", "stop")
            ],
            "otherwiseEffectData": effect_list("timer-usage", [
                chat("timer-usage", "Use !timer start, !timer pause or !timer stop.")]),
        }],
        user_cooldown=0, global_cooldown=2)
    timer["restrictionData"] = MODS_ONLY
    clear = custom_command(
        "clear", "!clear", "Empties the co-working task list (mods)",
        cowork_effects("clear", "action=clear"), user_cooldown=0, global_cooldown=2)
    clear["restrictionData"] = MODS_ONLY
    return [
        timer,
        custom_command("task", "!task", "Adds or replaces your co-working task",
                       cowork_effects("task", "action=task&%s&color=$encodeForUrl[$chatUserColor]&text=$encodeForUrl[$arg[all]]" % VIEWER),
                       user_cooldown=5, global_cooldown=0),
        custom_command("done", "!done", "Finishes your co-working task",
                       cowork_effects("done", "action=done&" + VIEWER),
                       user_cooldown=5, global_cooldown=0),
        custom_command("drop", "!drop", "Drops your co-working task",
                       cowork_effects("drop", "action=drop&" + VIEWER),
                       user_cooldown=5, global_cooldown=0),
        custom_command("mytask", "!mytask", "Shows your co-working task",
                       cowork_effects("mytask", "action=mytask&" + VIEWER),
                       user_cooldown=10, global_cooldown=0),
        clear,
    ]

def condition(name, left, comparison, right):
    return {
        "id": uid("cond:" + name),
        "type": "firebot:custom",
        "leftSideValue": left,
        "comparisonType": comparison,
        "rightSideValue": right,
    }


def conditional(name, conditions, then_effects, otherwise=None, mode="all"):
    effect = {
        "id": uid("effect:if-" + name),
        "type": "firebot:conditional-effects",
        "active": True,
        "ifs": [{
            "id": uid("if:" + name),
            "conditionData": {"mode": "inclusive" if mode == "any" else "exclusive",
                              "conditions": conditions},
            "effectData": effect_list(name + ":then", then_effects),
        }],
    }
    if otherwise is not None:
        effect["otherwiseEffectData"] = effect_list(name + ":else", otherwise)
    return effect


def scene_guard_conditions(prefix):
    """All must pass. Written to fail closed: Firebot skips a condition that
    throws, so an unreadable scene name must fail a condition by itself.
    Firebot keeps the last scene it saw after OBS disconnects, so the scene
    name alone cannot show that OBS is gone: check the connection too."""
    conds = [condition(prefix + ":obs-connected", "$obsIsConnected", "is", "true"),
             condition(prefix + ":scene-readable", "$obsSceneName", "matches regex",
                       r"^(?!unknown\b)[^\x24]")]
    for word in GUARDED_SCENE_WORDS:
        conds.append(condition(prefix + ":not-" + word, "$obsSceneName",
                               "does not contain (case-insensitive)", word))
    return conds


def custom_variable(name, variable, ttl):
    return {
        "id": uid("effect:var-" + name),
        "type": "firebot:customvariable",
        "active": True,
        "name": variable,
        "variableData": "1",
        "ttl": ttl,
        "propertyPath": "",
    }


def after_success(name):
    """What a try that worked costs, run only once the OBS or bridge call has
    gone through: start the shared cooldown and take the points, each only
    when the caller asked (a command does; a reward does not)."""
    stamp = conditional(
        "stamp-" + name,
        [condition("stamp-" + name, "$presetListArg[stampCooldown]", "is", "true")],
        [custom_variable("stamp-" + name, CONTROL_COOLDOWN_VARIABLE,
                         CONTROL_COOLDOWN_SECONDS)])
    roles = [{
        "id": uid("cond:charge:%s:not-%s" % (name, role)),
        "type": "firebot:viewerroles",
        "leftSideValue": "",
        "comparisonType": "doesn't have role",
        "rightSideValue": role,
    } for role in CONTROL_ROLES]
    charge = conditional(
        "charge-" + name,
        [condition("charge-" + name, "$presetListArg[cost]", "matches regex", "^[1-9]")] + roles,
        [{
            "id": uid("effect:charge-" + name),
            "type": "firebot:currency",
            "active": True,
            "currency": CURRENCY_ID_TOKEN,
            "action": "Remove",
            "target": "individual",
            "userTarget": "$username",
            "amount": "$presetListArg[cost]",
            "sendChat": False,
        }])
    return [stamp, charge]


def switch_scene_preset():
    allowed = "|".join(re.sub(r"([\\^.|?*+()\[\]{}])", r"\\\1", n)
                       for n in CHAT_SCENES.values())
    change = {
        "id": uid("effect:obs-change-scene"),
        "type": "ebiggz:obs-change-scene",
        "active": True,
        "sceneName": "$presetListArg[sceneName]",
        "custom": True,
    }
    body = conditional(
        "switch-scene",
        scene_guard_conditions("switch") + [
            # Only the three chat scenes: a reward or a typo can never aim
            # this preset at Private or any other scene. "(?![\\s\\S])" is
            # end of text, written without a dollar sign Firebot would read
            # as a variable.
            condition("switch:allowed", "$presetListArg[sceneName]", "matches regex",
                      "^(?:" + allowed + ")(?![\\s\\S])")],
        [change] + after_success("scene"))
    return preset("Chat control: switch scene", ["sceneName", "stampCooldown", "cost"], [body])


def set_goal_preset():
    # Firebot's HTTP effect reports success even when the bridge is down or
    # refuses; with runEffectsOnError its error list runs, and a bubbling stop
    # there keeps the cooldown, the charge and "goal set" from running.
    unreachable = chat("goal-unreachable", "The rowing feed is not reachable right now, "
                       "so the goal was not changed.")
    stop = {
        "id": uid("effect:goal-stop"),
        "type": "firebot:stop-effect-execution",
        "active": True,
        "target": "currentList",
        "bubbleStop": True,
    }
    put = {
        "id": uid("effect:goal-put"),
        "type": "firebot:http-request",
        "active": True,
        "url": BRIDGE_TOKEN + "/api/options",
        "method": "PUT",
        "body": '{"targets": {"distance_m": $presetListArg[metres]}}',
        "headers": [{"key": "Content-Type", "value": "application/json"}],
        "options": {"timeout": 5000, "runEffectsOnError": True},
        "errorEffects": effect_list("goal-put-error", [unreachable, stop]),
    }
    metres = "$presetListArg[metres]"
    valid = [
        # No sign, dot, exponent or space: only digits can reach the JSON body.
        condition("goal:digits-only", metres, "does not match regex", "[^0-9]"),
        condition("goal:shape", metres, "matches regex", "^[1-9][0-9]{3,4}"),
        condition("goal:min", metres, "is greater than or equal to", str(GOAL_MIN_M)),
        condition("goal:max", metres, "is less than or equal to", str(GOAL_MAX_M)),
    ]
    # One refusal line per viewer per half minute: a refusal does not start
    # the shared cooldown, so without this a viewer could make the streamer
    # account post as fast as they type.
    refused_var = "chatControlRefused-$userId"
    refuse = conditional(
        "goal-refusal-throttle",
        [condition("goal:refusal-free", "$customVariable[%s, null, free]" % refused_var,
                   "is", "free")],
        [chat("goal-refused", "Pick a rowing goal from %d to %d metres, like !goal 5000."
              % (GOAL_MIN_M, GOAL_MAX_M)),
         custom_variable("goal-refused", refused_var, REFUSAL_THROTTLE_SECONDS)])
    ok = chat("goal-set", "Rowing goal set to $presetListArg[metres] m.")
    inner = conditional("goal-valid", valid, [put] + after_success("goal") + [ok], [refuse])
    outer = conditional("goal-scene", scene_guard_conditions("goal"), [inner])
    return preset("Chat control: set rowing goal", ["metres", "stampCooldown", "cost"], [outer])


def preset(name, arg_names, effects):
    return {
        "id": uid("preset:" + name),
        "name": name,
        "args": [{"name": a} for a in arg_names],
        "effects": effect_list("preset:" + name, effects),
        "sortTags": [],
    }


def run_preset_effect(key, preset_def, args):
    return {
        "id": uid("effect:run-preset-" + key),
        "type": "firebot:run-effect-list",
        "active": True,
        "listType": "preset",
        "presetListId": preset_def["id"],
        "presetListArgs": args,
    }


def build_currency():
    currency_id = uid("currency:" + CURRENCY_NAME)
    return {currency_id: {
        "id": currency_id,
        "name": CURRENCY_NAME,
        "active": True,
        "limit": 0,
        "transfer": "Disallow",
        "interval": CURRENCY_INTERVAL_MINUTES,
        "payout": CURRENCY_PAYOUT,
        "offline": 0,
        "bonus": {},
    }}


def mark_moment_effects():
    """Firebot runs the next effect after one fails, so the order does not
    protect either mark; the chapter is listed first because it also works
    while the channel is offline."""
    note = "$presetListArg[note]"
    return [
        {
            "id": uid("effect:mark-obs-chapter"),
            "type": "firebot:run-program",
            "active": True,
            "programPath": ROWING_PROGRAM,
            # The note is URL-encoded and attached with "=" so that nothing a
            # viewer types can change how Run Program splits the line.
            "programArgs": "%s --note-urlencoded=$encodeForUrl[%s]" % (CHAPTER_SCRIPT, note),
            "waitForFinish": True,
            "hideWindow": True,
            "runDetached": False,
        },
        {
            "id": uid("effect:mark-twitch-marker"),
            "type": "firebot:create-stream-marker",
            "active": True,
            "description": note,
        },
    ]


def mark_preset():
    return preset(MARK_PRESET_NAME, ["note"], mark_moment_effects())


def build_presets():
    presets = [switch_scene_preset(), set_goal_preset(), mark_preset()]
    return {p["id"]: p for p in presets}


def role_conditions(key, comparison="has role"):
    return [{
        "id": uid("cond:%s:role-%s" % (key, role)),
        "type": "firebot:viewerroles",
        "leftSideValue": "",
        "comparisonType": comparison,
        "rightSideValue": role,
    } for role in CONTROL_ROLES]


def control_command(key, trigger, description, preset_def, args, cost):
    """Cooldown, roles and price live here, in the command: a channel-point
    reward runs the preset on its own, with its own cooldown and no price, and
    still gets the scene guard. The preset starts the cooldown and takes the
    points only after its OBS or bridge call has gone through, so a refused
    try costs nobody anything. The streamer and mods skip both."""
    free = condition(key + ":cooldown-free",
                     "$customVariable[%s, null, free]" % CONTROL_COOLDOWN_VARIABLE,
                     "is", "free")
    can_pay = condition(key + ":can-pay",
                        "$currency[%s, $username]" % CURRENCY_NAME,
                        "is greater than or equal to", str(cost))
    run = run_preset_effect(key, preset_def, {**args, "cost": str(cost)})
    pay_gate = conditional(key + "-pay", [can_pay] + role_conditions(key + ":pay"),
                           [run], mode="any")
    gate = conditional(key + "-cooldown", [free] + role_conditions(key), [pay_gate],
                       mode="any")
    # The shared cooldown is the only one: Firebot's per-command cooldowns
    # would give each command its own and would block mods.
    return custom_command(key, trigger, description, [gate],
                          user_cooldown=0, global_cooldown=0)


def build_commands():
    socials = " | ".join("%s %s" % (n, u) for n, u in LINKS.items())
    voice = (
        "I write code hands-free with Talon Voice: I speak short commands "
        "instead of typing, and the alphabet comes from Talon too. "
        "Cursorless adds the colored dots over each word on screen, so I can "
        "say which one to change. Ask me how it works!"
    )
    rowing = [
        {
            "id": uid("effect:rowing-program"),
            "type": "firebot:run-program",
            "active": True,
            "programPath": ROWING_PROGRAM,
            "programArgs": ROWING_SCRIPT,
            "waitForFinish": True,
            "hideWindow": True,
            "runDetached": False,
        },
        chat("rowing", "$effectOutput[programResponse]"),
    ]

    def now_program(key, args):
        return {
            "id": uid("effect:%s-program" % key),
            "type": "firebot:run-program",
            "active": True,
            "programPath": ROWING_PROGRAM,
            "programArgs": args,
            "waitForFinish": True,
            "hideWindow": True,
            "runDetached": False,
        }

    # $encodeForUrl is encodeURIComponent: it escapes spaces and quotes, so
    # the text stays one argument. It leaves ! * ' ( ) as they are, which is
    # harmless because run-program spawns without a shell.
    now = [now_program("now", NOW_SCRIPT + " set $encodeForUrl[$arg[all]]"),
           chat("now", "$effectOutput[programResponse]")]
    project = [now_program("project", NOW_SCRIPT + " show"),
               chat("project", "$effectOutput[programResponse]")]

    switch_preset = switch_scene_preset()
    goal_preset = set_goal_preset()
    control = [
        control_command(key, "!" + key,
                        "Switch OBS to the %s scene (%d %s, guarded, shared 2-minute cooldown)"
                        % (name, COST_SCENE, CURRENCY_NAME),
                        switch_preset, {"sceneName": name, "stampCooldown": "true"}, COST_SCENE)
        for key, name in CHAT_SCENES.items()
    ]
    control.append(control_command(
        "goal", "!goal",
        "Set the rowing goal, %d to %d metres (%d %s, guarded, shared cooldown)"
        % (GOAL_MIN_M, GOAL_MAX_M, COST_GOAL, CURRENCY_NAME),
        goal_preset, {"metres": "$arg[0]", "stampCooldown": "true"}, COST_GOAL))

    marker = custom_command(
        "marker", "!marker",
        "Marks a moment on Twitch and in the OBS recording; broadcaster and mods only",
        [run_preset_effect("marker", mark_preset(), {"note": "$arg[all]"})],
        user_cooldown=5, global_cooldown=5, restriction=MODS_ONLY["restrictions"][0])

    # The chat-list text is built after the commands below so it only names
    # commands that are active (no pointer to the inactive !discord).
    commands = [
        custom_command("socials", "!socials", "Links from the channel's panels",
                       [chat("socials", "Find me elsewhere: " + socials)]),
        custom_command("discord", "!discord",
                       "Inactive: the channel panels show no Discord link yet",
                       [chat("discord", "There is no Discord server link on this channel yet.")],
                       active=False),
        custom_command("lurk", "!lurk", "Thanks a lurker",
                       [chat("lurk", "$userDisplayName is lurking. Thanks for hanging out, "
                                     "and enjoy the stream!")]),
        custom_command("rowing", "!rowing",
                       "Current rowing session, read from the PM5 bridge",
                       rowing, user_cooldown=30, global_cooldown=15),
        custom_command("now", "!now",
                       "Streamer only: sets the line on the Now working on overlay",
                       now, user_cooldown=0, global_cooldown=3,
                       restriction=BROADCASTER_ONLY),
        custom_command("project", "!project",
                       "What the streamer says they are working on",
                       project, user_cooldown=30, global_cooldown=10),
        custom_command("voice", "!voice", "What Talon is and how the streamer uses it",
                       [chat("voice", voice)]),
    ] + cowork_commands() + control
    # !marker is for mods, so the public list leaves it out.
    commands.append(marker)
    active_triggers = ["!commands"] + [c["trigger"] for c in commands
                                       if c["active"] and c is not marker]
    active_triggers.append("!uptime")
    # Chat control costs points and a short viewer gets no reply, so this line
    # is where a viewer learns the price and how to check their balance.
    prices = {"!" + key: COST_SCENE for key in CHAT_SCENES}
    prices["!goal"] = COST_GOAL
    listing = ", ".join(
        "%s (%d)" % (t, prices[t]) if t in prices else t for t in sorted(active_triggers))
    commands.insert(0, custom_command(
        "commands", "!commands", "Lists the chat commands",
        [chat("commands", "Chat commands: %s. Prices are in %s, earned by watching: "
                          "check yours with !stream-points." % (listing, CURRENCY_NAME))]))

    return {
        "customCommands": {c["id"]: c for c in commands},
        # Firebot's own !commands posts a firebot.app profile link and uploads
        # the command list to Firebot's cloud; ours lists the commands in chat.
        "systemCommandOverrides": {
            "firebot:commandlist": {
                "id": "firebot:commandlist",
                "active": False,
                "trigger": "!commands",
                "cooldown": {"user": 0, "global": 0},
            }
        },
    }


def build_counters():
    counter_id = uid("counter:rotation")
    return {counter_id: {
        "id": counter_id,
        "name": ROTATION_COUNTER,
        "value": 0,
        "saveToTxtFile": False,
        # Firebot runs these after every update and throws when they are absent.
        "updateEffects": effect_list("counter-update", []),
        "minimumEffects": effect_list("counter-minimum", []),
        "maximumEffects": effect_list("counter-maximum", []),
    }}


def run_command_effect(key):
    return {
        "id": uid("effect:timer-run-" + key),
        "type": "firebot:runcommand",
        "active": True,
        "commandType": "custom",
        "commandId": uid("command:" + key),
        "args": "",
        "enforceRestrictions": False,
    }


def set_counter_effect(key, counter_id, value):
    return {
        "id": uid("effect:timer-set-" + key),
        "type": "firebot:update-counter",
        "active": True,
        "counterId": counter_id,
        "mode": "set",
        "value": str(value),
    }


def build_timers():
    counter_id = next(iter(build_counters()))
    rotation = {
        "id": uid("effect:timer-rotation"),
        "type": "firebot:conditional-effects",
        "active": True,
        "ifs": [{
            "id": uid("if:timer-socials"),
            "conditionData": {
                "mode": "all",
                "conditions": [{
                    "id": uid("cond:timer-socials"),
                    "type": "firebot:custom",
                    "leftSideValue": "$counter[%s]" % ROTATION_COUNTER,
                    "comparisonType": "is",
                    "rightSideValue": "0",
                }],
            },
            "effectData": effect_list("timer-socials", [
                run_command_effect("socials"),
                set_counter_effect("to-1", counter_id, 1),
            ]),
        }],
        "otherwiseEffectData": effect_list("timer-commands", [
            run_command_effect("commands"),
            set_counter_effect("to-0", counter_id, 0),
        ]),
    }
    timer_id = uid("timer:rotation")
    return {timer_id: {
        "id": timer_id,
        "name": "Rotate !socials and !commands",
        "active": True,
        "interval": TIMER_INTERVAL_SECONDS,
        "requiredChatLines": TIMER_REQUIRED_CHAT_LINES,
        "onlyWhenLive": True,
        "effects": effect_list("timer", [rotation]),
        "sortTags": [],
    }}


def build_settings():
    # Firebot only tags an HTML effect with its overlay instance when instances
    # are switched on and the name is registered; without the tag the Stream
    # 1080p overlay page logs "Event is for a different instance" and drops it.
    return {"settings": {"useOverlayInstances": True,
                         "overlayInstances": [OVERLAY_INSTANCE]}}


def build_all():
    return {
        "settings.json": build_settings(),
        "commands.json": build_commands(),
        "events.json": build_events(),
        "effectqueues.json": build_effect_queues(),
        "timers.json": build_timers(),
        "counters.json": build_counters(),
        "presets.json": build_presets(),
        "currency.json": build_currency(),
    }


def render(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true",
                        help="fail if firebot/setup/ differs from what this script generates")
    args = parser.parse_args()
    stale = []
    for name, data in build_all().items():
        path = SETUP_DIR / name
        text = render(data)
        if args.check:
            if not path.exists() or path.read_text() != text:
                stale.append(name)
        else:
            SETUP_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print("wrote", path)
    if stale:
        print("stale: " + ", ".join(stale) + " (run python3 firebot/build-setup.py)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

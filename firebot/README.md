# Firebot setup (alerts, chat commands, timer, chat control of OBS)

Setup files for Firebot 5.66.7 (Main profile) on the streaming MacBook, plus
the script that imports them. Nothing here holds a token or key.

| File | What it is |
| --- | --- |
| `setup/commands.json` | Custom commands `!commands`, `!socials`, `!discord`, `!lurk`, `!rowing`, `!voice`, `!now`, `!project`, the chat-control commands `!cam`, `!code`, `!chat` and `!goal`, the mod-only `!marker`, and an override that turns Firebot's own `!commands` off |
| `setup/events.json` | Overlay alerts for follow, raid, sub, gift (community and single) and cheer |
| `setup/effectqueues.json` | One effect queue that runs the alerts one after another, so banners never cover each other |
| `setup/timers.json` | One timer: every 20 minutes, after at least 10 chat lines, rotates `!socials` and `!commands` |
| `setup/counters.json` | The counter that remembers which one the timer posted last |
| `setup/presets.json` | Three Firebot preset effect lists: `Chat control: switch scene` and `Chat control: set rowing goal`, that `!cam`, `!code`, `!chat` and `!goal` run, and `Mark moment` (an OBS recording chapter, then Create Stream Marker) |
| `setup/currency.json` | The `Stream Points` currency viewers earn by watching and spend on chat control |
| `setup/settings.json` | Switches overlay instances on so alerts reach the `Stream 1080p` overlay |
| (in `commands.json`, `events.json`) | Co-working commands `!timer`, `!task`, `!done`, `!drop`, `!mytask`, `!clear`, and a stream-online event that resets the co-working page; see Co-working below |
| `obs-chapter.py` | What `Mark moment` runs for the chapter: one obs-websocket `CreateRecordChapter` request |
| `rowing-snapshot.py` | What `!rowing` runs: reads the PM5 bridge and prints one chat line |
| `now-command.py` | What `!now` and `!project` run: sets and reads the line behind the control center's Now overlay |
| `build-setup.py` | Generates `setup/*.json` (edit this, not the JSON; `--check` fails if stale) |
| `install.py` | Imports the setup into a profile |
| `tests/` | `python3 firebot/tests/test_firebot_setup.py` |

`!marker [note]` is for the broadcaster and mods; it is left out of the public `!commands` list.
`!uptime` is Firebot's own command and stays as it is.

`install.py` also connects Firebot's OBS integration to obs-websocket (see
Chat control).

## What each piece does

- **Alerts** go through one queue, so each shows in full before the next
  starts (a raid goes ahead of waiting follows). Each shows for 8 seconds as a banner at the top of the `Stream 1080p`
  overlay (x 380 to 1540, y 40 to 170), clear of the side chat panel. Follow
  and raid are on. Sub, gift and cheer are built but switched **off**: Twitch
  sends those events only to Affiliates. When the channel becomes an
  Affiliate, switch them on in Firebot's Events tab; later imports keep
  whatever you chose.
- **Links** come from the Twitch channel's About panels: website, Bluesky and
  LinkedIn. The panels show no Discord or YouTube link, so none is used and
  `!discord` ships **inactive**. To enable it, put the invite in the `discord`
  command in `build-setup.py` and set `active=True`, rebuild, import again.
- **`!commands`** lists the active commands in chat. Firebot's built-in
  `!commands` is switched off because it uploads the command list to
  firebot.app and posts a link there.
- **`!rowing`** runs `rowing-snapshot.py` with `/usr/bin/python3`, which asks
  the bridge on the tailnet for its latest reading. It says nobody is rowing
  when the bridge is silent or the erg is not linked, and that the feed is not
  reachable when the bridge is down.
- **`!now <text>`** (streamer only) sets the line on the control center's
  `/now` overlay; **`!project`** (anyone) says what it currently holds.
  `now-command.py` talks to `http://127.0.0.1:7400/api/now` (override with
  `OCC_NOW_URL`), so Firebot and the control center must run on the same
  machine: the control center refuses writes whose Host is not loopback or that
  carry a proxy header or a non-loopback Origin. A machine on the LAN that forges
  its Host header still gets through, so treat the line as unauthenticated. Firebot
  hands the text over percent-encoded (`$encodeForUrl`), so nothing a viewer
  types reaches the program's argument parsing. Text is one line of at most
  80 characters. The importer copies the script beside `rowing-snapshot.py`.
- **Timer** runs only while live (`onlyWhenLive`), so it never posts offline.
- Commands have a 10-15 second shared cooldown and a 30 second per-viewer one, except `!now` (3 seconds shared, none per viewer; only the streamer can use it), the co-working commands (0-2 seconds shared and 0-10 seconds per viewer) and the four chat-control commands, which use the shared 2-minute cooldown described under Chat control.

## Co-working

The control center's `/cowork` page (an OBS browser source) and `/api/cowork`
hold a 50 minute work / 10 minute break timer and a chat task list. Firebot's
HTTP Request effects call the API at `http://localhost:7400/api/cowork`, so
the control center must run on the same machine as Firebot.

- `!timer start|pause|stop`: streamer and mods only (a Firebot permissions
  restriction). `start` resumes a paused timer.
- `!task <text>` adds or replaces your task; `!done` and `!drop` end it;
  `!mytask` shows it. `!clear` empties the list (streamer and mods only).
  The list holds 10 rows.
- When the stream goes online, the Stream online event calls `action=reset`:
  an empty list and no sprint carried over.
- Viewer text is sent URL-encoded in the query string (`$encodeForUrl`), and
  the API's one-line answer (`format=text`) is posted back to chat.
- `!task` sends the viewer's chat color (`$chatUserColor`, URL-encoded);
  Firebot fills in a color for viewers who never picked one. A call with no
  color, such as curl, gets a fixed color derived from the login.
- The API does not check who is calling: it listens on the local network, so
  the mod-only rule is Firebot's. Do not expose port 7400 beyond the tailnet.

By hand: `curl -X POST 'localhost:7400/api/cowork?action=start&format=text'`.

## Chat control of OBS

| Command | Does |
| --- | --- |
| `!cam` | switches OBS to `[1080p] Chat + Cam` |
| `!code` | switches to `[1080p] Screen Share` |
| `!chat` | switches to `[1080p] Screen + Side` |
| `!goal <metres>` | sends `PUT /api/options` with `{"targets": {"distance_m": N}}` to the PM5 bridge, for N from 1000 to 10000 whole metres; anything else gets one chat line asking for 1000 to 10000 (at most one per viewer every 30 seconds); if the bridge is down the goal stays and one line says the rowing feed is not reachable |

- **Guard.** Nothing happens, and nothing is said, while OBS's current scene
  name contains `Private`, `Muted`, `Starting Soon`, `Stream Ending` or
  `Displayd` (any capitals), or OBS cannot be read. The check lives in the
  presets, so a channel-point reward that runs a preset gets it too. The scene
  preset also refuses any scene other than the three above.
- **Price.** Viewers pay in the Firebot currency `Stream Points`, earned by
  watching: 10 points every 5 minutes while live (about 120 an hour). A scene
  switch costs 50 points and `!goal` costs 100. Points are taken only after the
  switch or the bridge call went through, never for a refused try. The streamer
  and mods pay nothing. A viewer short of points, or inside the cooldown, gets no
  reply. The import adds the currency, or reuses one already named
  `Stream Points` in the profile. Points accrue only while Firebot is signed in
  to Twitch. Viewers see the prices in the `!commands` line and their balance with
  `!stream-points`, the balance command Firebot creates for every currency.
- **Cooldown.** One shared 2-minute cooldown (the custom variable
  `chatControlCooldown`, expiring after 120 s) covers all four commands. A try
  that the guard, the number check, the price or a down bridge refuses does not
  start it. The streamer and
  mods skip it. The commands carry no cooldown of Firebot's own.
- **Presets for rewards.** Once the channel is a Twitch Affiliate, add a
  channel-point reward whose effect is *Run Effect List > Preset*:
  `Chat control: switch scene` with `sceneName` set to one of the three scene
  names, or `Chat control: set rowing goal` with `metres`. Leave `stampCooldown`
  and `cost` empty: a filled `stampCooldown` starts the chat cooldown and a
  filled `cost` takes Stream Points from the redeemer on top of their channel points.
- **OBS connection.** The import reads the obs-websocket server password from
  OBS's own config (`~/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json`)
  and stores it in Firebot's OBS integration settings (the profile's
  `integrations.json`, written owner-only), the one place Firebot keeps it. It
  is never in this repo, in `setup/`, in the output or in a log. The import
  refuses if OBS has no websocket password set. `--obs-config PATH` reads a
  different config; `--no-obs` leaves the integration as it is.
- **Bridge.** `!goal` calls the bridge at `http://mini1.hippo-tilapia.ts.net:8765`
  (`--bridge-url` changes it).
- **Scene names** are those in the OBS collection on the streaming MacBook; if a
  scene is renamed, change `CHAT_SCENES` in `build-setup.py`, rebuild and import
  again.

## Marking moments

The `Mark moment` preset takes one argument, `note`, and runs two effects:

1. Run Program `obs-chapter.py`, which adds a chapter named after the note to
   OBS's current recording (an empty note becomes "Marked moment"). It reads
   OBS's own obs-websocket config for the port and password at run time. It
   is listed first because it also works while OBS records and the channel is
   offline; a failed effect does not stop the next one.
2. Create Stream Marker with the note as its description. Twitch accepts this
   only while live, and only with Store past broadcasts switched on.

`!marker [note]` runs the preset for the broadcaster and mods (5 s cooldown).
Run the preset from Firebot's Effects tab to mark without chat. The note
reaches the script URL-encoded (`$encodeForUrl`), so a viewer-typed note cannot
change how Run Program splits its line.

**Recording format.** OBS writes chapters only in Hybrid MP4 or Hybrid MOV: Settings >
Output > Recording > Recording Format. In MKV, FLV, plain MP4 or plain MOV the chapter request is
refused. Firebot counts Run Program as successful whatever the exit code and
logs its error output only in debug mode, so a refused chapter leaves no
trace by default: check the format before streaming. The Twitch marker is
unaffected.

`scripts/stream-markers` turns the marks into lists and clips after the stream;
see the README at the top of the repo.

## Importing

Do this only when **not live**, with **Firebot quit**.

1. Check the channel is offline and OBS is not streaming or recording.
2. Quit Firebot.
3. From a copy of this repo on the MacBook:

   ```bash
   python3 firebot/install.py --confirmed-offline --dry-run   # what it would write
   python3 firebot/install.py --confirmed-offline
   ```

`install.py` refuses unless you pass `--confirmed-offline`, takes the shared
stream-edit lock first (`~/.local/state/stream-edits.lock`, made with `mkdir`;
pass `--lock-held` if your session already holds it), refuses while any
Firebot runs (a test copy on a scratch folder counts), copies the whole
profile to
`~/Library/Application Support/Firebot/v5/backups/firebot-basics-<time>/Main`
(this copy holds Twitch sign-in data and, from the second import on, the OBS
websocket password: keep it out of git), then merges. It
replaces its own records by id, keeps your other commands, events and timers,
and keeps the counter's value. It writes the OBS integration settings (above) and copies `rowing-snapshot.py` and `obs-chapter.py` to
`~/.local/share/firebot-basics/`.

To undo: quit Firebot and copy the backup folder's contents back over
`profiles/Main`.

Overlay instances: the import turns on Firebot's "use overlay instances"
setting and registers `Stream 1080p`. Without it Firebot sends the alert
untagged and the overlay page drops it ("Event is for a different instance").
The `Stream 1080p` page now ignores effects that name no instance, so give
every overlay effect you add that instance.

`--no-chat` imports a chat-silent copy (every Chat effect becomes a log line)
for local tests, with `--data-dir` pointing at a scratch copy of the data
folder. Quit every Firebot before each import, then launch a test Firebot against it with a dummy first argument, because
Firebot skips the first one:

```bash
"/Applications/Firebot.app/Contents/MacOS/Firebot v5" test --fbuser-data-directory=/path/to/scratch
```

Without the dummy argument the flag is ignored and Firebot opens the real
profile.

## Checks

- Commands: `curl localhost:7472/api/v1/commands/custom` and
  `.../commands/system` list every command.
- Alerts: post an alert's effects to `POST /api/v1/effects` with a
  `triggerData` holding `username` and `userDisplayName`, with the
  `Stream 1080p` overlay open. That API runs effects as an API trigger, where
  event-only variables such as `$raidViewerCount` are refused, so test those
  by swapping in literals or by Firebot's Events tab "test" button.
- Mark moment preset (run in Firebot's own engine, as the review asked): import
  with `--no-chat` into a scratch data folder that has no `auth-twitch.json`,
  set `webServerPort` in its `settings.json` to a free port, point the
  preset's Run Program args at a stand-in obs-websocket with `--config` and
  `--port`, and start a second Firebot beside the real one with both
  `--fbuser-data-directory=<scratch>` and `--user-data-dir=<other scratch>`
  (the second flag is what gets past Firebot's single-instance lock). Then
  `POST /api/v1/effects/preset/<id>` with `{"username": "x", "args": {"note": "..."}}`
  should send `CreateRecordChapter` carrying the note, and the log should
  show Create Stream Marker skipped for lack of a Twitch sign-in.
- Timer: a copy with `interval` 10, `requiredChatLines` 0 and `onlyWhenLive`
  false should alternate the two messages in the log.

Posting to Twitch chat needs Firebot signed in to Twitch. Nothing in this
folder posts anything by itself while the channel is offline.

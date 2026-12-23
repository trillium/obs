# OBS Streaming Setup

Streaming tools, scenes, overlays, and utilities for dual-streaming to YouTube and Twitch.

## Directory Layout

```
obs/
├── go-live.py          # Post go-live announcements (Bluesky, Twitter, Discord)
├── PRE-STREAM.md       # Pre-stream checklist (grow over time)
├── firebot/            # Firebot alerts, chat commands, timer, chat control of OBS and the importer
├── scripts/            # Local CLI tools (imessage toggle, stream-mode, etc.)
├── obs-listener/       # OBS WebSocket listener (Next.js app)
├── overlays/           # HTML overlays (starting-soon, be-right-back)
├── profiles/           # OBS profiles
├── scenes/             # OBS scene collections
└── GET_STREAMING_PLAN.md
```

## Tools

### Person Blur filter for OBS — moved

Keeps the speaker sharp and blurs the rest of a webcam source. The **Person Blur** OBS filter, the Rust `person-blur` crate and its C API now live in their own MIT-licensed repository, [trillium/person-blur](https://github.com/trillium/person-blur). Its README has the build and install steps: `obs-person-blur/scripts/build-bundle.sh` there builds an ad-hoc signed `person-blur.plugin` for OBS 32 on Apple silicon. Their earlier history stays in this repository's git log.

### `firebot` — Alerts, Chat Commands, a Timer and Chat Control of OBS

Setup files and an importer for Firebot's follow/raid alerts, `!socials`, `!commands`, `!lurk`, `!rowing`, `!voice`, `!now`, `!project`, a mod-only `!marker` (Twitch marker plus OBS chapter), a rotating chat timer, and `!cam`, `!code`, `!chat` and `!goal`, which let viewers spend Firebot points to switch scenes and set the rowing goal (guarded against private scenes). See [firebot/README.md](firebot/README.md).

### `obs-control-center` — the `/now` overlay

`/now` is a 440x146 browser source for the slot under the code in Screen + Side. It shows one line from `GET`/`POST /api/now` (up to 80 characters, kept in `~/.local/state/obs-control-center/now.json`, or `OCC_NOW_FILE`; POST accepts only requests that name this machine: a loopback Host, no proxy header, a loopback Origin when one is sent. That stops other machines using the LAN address and web pages in a browser, but a machine on the LAN or tailnet that forges its Host header still gets through, since the framework gives handlers no socket peer) and each agent (claude, pi, agy) as working, waiting or idle. Agent status is read server-side from the herdr web bridge (`HERDR_BRIDGE_URL`, default `http://127.0.0.1:8787`; the page shows every agent offline when it is down). A project name appears next to an agent only when it matches one of the `OCC_GITHUB_OWNER` account's public GitHub repositories (list refreshed hourly); pane text, titles, folders and branches never leave the server.

### `obs-zoom` — Zoom to the cursor

A Lua script that toggles a 2x zoom on the screen capture, following the cursor inside the 1440x810 screen box, plus the Move transition setup. Named hotkey `obs_zoom_to_cursor.toggle` (Control+Option+Z); Talon can trigger it with obs-websocket `TriggerHotkeyByName`. See [scripts/obs-zoom/README.md](scripts/obs-zoom/README.md).

### `scene-token` — Keep the StreamElements Token out of Git

A git filter that stores the StreamElements overlay URL in `scenes/*.json`
with its token replaced, while OBS keeps reading the real one. Run
`scripts/scene-token install` once in every clone where OBS saves into
`scenes/`. See [scenes/README.md](scenes/README.md#streamelements-overlay-token).

### `imessage` — Toggle iMessage for Streaming

Disables iMessage on this Mac by unregistering the `imagent` daemon via `launchctl`. Messages continue to arrive on other devices normally and will sync back when re-enabled.

```bash
imessage off      # Quit Messages.app, stop imagent daemon
imessage on       # Restart imagent daemon
imessage status   # Check if imagent is running
```

Installed to `~/bin/imessage` via symlink.

**How it works:** `launchctl bootout` fully unregisters the daemon so launchd won't respawn it (on crash, Mach port lookup, or distributed notification). `launchctl bootstrap` brings it back.

### `stream-markers` — Chapter List, Highlight List and Clips

After a stream, reads the broadcast's Twitch markers (Helix) and the local recording's chapters, and prints a YouTube chapter list and a highlight list with times and notes. Marks come from Firebot's `Mark moment` preset / `!marker` (see [firebot/README.md](firebot/README.md)).

```bash
scripts/stream-markers                                   # latest past broadcast's Twitch markers
scripts/stream-markers --recording rec.mp4               # plus the recording's OBS chapters
scripts/stream-markers --recording rec.mp4 --cut         # clips: 30 s before to 60 s after each chapter
```

- Needs `uv`, and `ffmpeg`/`ffprobe` for the recording and clips.
- Twitch's **Store past broadcasts** must be on, or there is no past broadcast to read markers from.
- The Twitch sign-in is read at run time from Firebot's `auth-twitch.json` and sent only as a header: never an argument, never printed. If Twitch rejects it, open Firebot for a minute so it refreshes the token.
- Chapters exist only in Hybrid MP4 or Hybrid MOV recordings (not plain MP4, MOV or MKV). Clips are stream-copied (start on the keyframe at or before the cut); `--reencode` makes them frame-exact.
- `scripts/test-stream-markers` runs against a local stand-in for Twitch and real ffmpeg on generated recordings.

### `stream-mode` — Lean the MacBook Down for a Stream

Pauses background services before going live and resumes them afterwards, so the
machine spends its cores on OBS instead of on short-lived processes.

```bash
stream-mode on [--force] [--net]   # pause what the service list marks; save exactly what it stopped
stream-mode off                    # resume exactly the saved list; safe to run twice
stream-mode status [--net]         # mode, paused list, frozen watchers, crew place, network, unlisted services
stream-mode reading [--minutes N]  # busy cores, P/E split, process starts a second, top processes
```

- `on` refuses while the crew work place is running a task (override with
  `--force`), stops it, boots out each `pause` login service that is loaded
  (skipping stopped ones), and `SIGSTOP`s the process trees matching each
  `freeze` pattern (herdr pane watchers and their children). It writes each
  item to `~/.local/state/obs-stream-mode/paused.txt` *before* stopping it, so
  `off` also recovers an interrupted `on`.
- `on` and `status` print a network line: wired or Wi-Fi, and on Wi-Fi the
  signal, noise and MCS, warning below -67 dBm. `--net` adds a
  `networkQuality` upload test (`-d`, which skips the download half).
- `reading` measures one forward window of N minutes (default 1): `top` for
  the top processes, the PID counter for process starts a second, and `top`'s
  idle figure for the busy cores, unless system-monitor's
  `~/code/system-monitor/data/history.jsonl` (one
  `{"epoch": ..., "cpu": {"per_core": [...]}}` row a second, E-cores first) has
  rows in that window: then the busy cores and the P-core/E-core split both come
  from the history. Each run appends one
  JSON line, with the mode, to `~/.local/state/obs-stream-mode/readings.jsonl`.
- The freeze holds only the processes `on` found. A watcher's owner can start a
  new one while streaming (an agent session re-arms its watcher when a turn ends),
  so while mode is ON `status` lists each frozen process as stopped, gone or
  `RUNNING`, names every live process a `freeze` pattern matches that is not
  frozen, and prints a `WARNING` when any of them run. Running `on` again
  freezes them; `off` continues them with the rest.
- A `freeze` pattern is matched against full command lines, so keep it out of the
  command line you run `stream-mode on` from (a scripted `bash -c` or `eval`
  that spells the pattern out would be frozen too); typed at a terminal it is safe.
- `off` bootstraps each paused job, so a `pause` job with `RunAtLoad` runs once
  at `off`; mark only jobs that are safe to run at load. Run `on` from a normal
  terminal, not from inside the crew work place (it refuses, even with `--force`).
- The real service list is private and lives only on the MacBook at
  `~/.config/obs-stream-mode/services.tsv` (label, group, action). Copy
  `scripts/stream-mode.services.example.tsv` to start one.
- Installed to `~/bin/stream-mode` via symlink to `~/code/obs/scripts/stream-mode`,
  so it runs the version that checkout has; pull there after a merge.
- `scripts/test-stream-mode` runs `on`/`off`/`status`/`reading` against a
  stand-in `launchctl` and real processes.

### `obs-audio-check` — Bring Back Browser Audio Before Going Live

OBS on the MacBook hears the browsers through ScreenCaptureKit audio captures
(`AudioCaptureChrome`, `AudioCaptureChromeBeta`, `AudioCaptureFirefox`, and the
muted `System audio capture`). OBS shows no warning when they go silent:

- OBS starts, or loads the scene collection, while the displays are asleep: the
  capture fails to create ("Failed to create source" in OBS's log) and stays
  empty until the collection loads again.
- The display turns off after the capture started (idle display sleep or
  `pmset displaysleepnow`): ScreenCaptureKit stops the stream ("Stream stopped
  as no capture source was not found") and OBS never restarts it.
- The browser was closed when the capture last started: the capture holds no
  app, so it hears nothing after the browser opens.

```bash
scripts/obs-audio-check          # wake the display, bring the captures back, check OBS's log
scripts/obs-audio-check --check  # only list captures OBS failed to create; changes nothing
```

A run wakes the displays and waits for the main one, reloads the scene
collection (switching to another collection and back) if a capture was not
created, restarts every capture (a stopped one through its Reactivate button, a
running one by applying its settings again), and reads OBS's log for capture
failures written during the run. It warns about app captures whose browser is
not open, and fails while the screen is locked, because the lock screen turns
the display off again within a minute. While any OBS output runs it never
reloads and restarts only the captures that stopped. Exit 0 = all running; 2 =
a capture is still missing or failed to start, or the screen is locked, with
the fix printed; 3 = the check could not finish, such as when OBS's WebSocket
server cannot be reached. It reads the WebSocket password from OBS's own
`plugin_config/obs-websocket/config.json` and never prints it.
`scripts/test-obs-audio-check` runs it against a stand-in obs-websocket server.

### `feed-doctor` — Rowing Overlay Triage

Pinpoints a frozen rowing-metrics overlay in seconds by walking the live
chain (PM5 erg → `pm5-ha-bridge` on mini1 → `:8765` overlay server →
WebSocket data freshness), first failure wins. Read-only, no credentials,
stdlib only.

```bash
scripts/feed-doctor              # live check (ssh to mini1 + tailnet HTTP/WS)
scripts/feed-doctor --self-test  # canned healthy + frozen scenarios, loopback only
scripts/feed-doctor --log-file <recorded bridge log>  # offline triage
```

Exit 0 = overlay LIVE (one OK line); 2 = broken link named + fix hint;
3 = checker could not probe. Chain details (bridge log path, endpoints)
are the mini1 `pm5-ha-bridge` README + this script's `--help`.

### `go-live.py` — Stream Announcements

Posts go-live messages to Bluesky, Twitter, and copies to clipboard for Discord.

```bash
python go-live.py                          # Default message from .go-live.env
python go-live.py "Custom message"         # Custom message
python go-live.py --dry-run                # Preview without posting
python go-live.py --skip bluesky           # Skip a platform
```

Requires `.go-live.env` with credentials (see `.go-live.env.example`).

## Firebot Overlays

Stream graphics (chat panel, alerts) come from Firebot's overlay system, not
individual web pages. One overlay *instance* = one OBS browser source
(1920x1080); widgets are laid out *inside* it with exact canvas coordinates.

### Manual path (in the Firebot app)

1. Sidebar **Overlays** → Manage Instances → Create New Instance, e.g.
   `Stream 1080p`. The instance URL is
   `http://localhost:7472/overlay/?instance=<Name>`.
2. Sidebar **Triggers → Overlay Widgets** → New Overlay Widget → type
   **Chat** (or Text/Image/Counter/Progress Bar), pick the instance, set exact
   **x/y/width/height**. Our side panel: `x=1440 y=270 w=480 h=810`.
3. In OBS add a browser source with the instance URL at 1920x1080, position
   (0,0). Verify with pixels: `SaveSourceScreenshot` on the source, plus a
   live message (chat widgets only render real Twitch events).

Docs: https://docs.firebot.app/v5/core/overlay-widgets

### File path (no UI — Firebot must be QUIT)

Firebot is open source (`crowbartools/Firebot`, cloned under
`third-party/`). Source-verified facts:

- No HTTP API exists for overlay/instance CRUD (`src/server/api/v1/` has
  effects, commands, counters… no overlays). The overlay page picks its
  instance from `?instance=<Name>` (`src/resources/overlay/js/main.js`).
- Instances are plain strings: `profiles/Main/settings.json →
  settings.overlayInstances: string[]`. Firebot 5.66.7 also tags effects such as
  HTML with their instance only when `settings.useOverlayInstances` is `true`;
  otherwise the instance's overlay page drops them (a top-level
  `OverlayInstances` key is not read). `firebot/install.py` sets both.
- Widgets are single records in `profiles/Main/overlay-widgets.json` keyed by
  id, shaped as `OverlayWidgetConfig`
  (`{id, name, type: "firebot:chat", active, position: {x,y,width,height},
  overlayInstance: "<Name>", settings: ChatWidgetSettings}` — see
  `src/types/overlay-widgets.ts` and
  `src/backend/overlay-widgets/builtin-types/chat/chat.ts`).
- Never write these files while Firebot runs (in-memory NeDB state wins).

Procedure: back up `profiles/Main/`, quit Firebot, append the instance name,
write the widget record, relaunch, check the instance URL → 200, swap OBS
sources, send a test message, screenshot-verify.

Live inventory: instance `Stream 1080p`, widget `Side Panel Chat`
(`firebot:chat`, compact, badges, 25s auto-remove) → OBS source
`Firebot Stream Overlay` in `[1080p] Screen + Side`.

## MacBook OBS setup (OBS 32.2.1, Live Stream profile)

Kept state after the OBS health fixes. Keys and token-bearing URLs are never written here.

- **Outputs:** the Aitum Multistream YouTube output lives in the `Live Stream` profile (not `Untitled`). Twitch is the profile's own service, so there is no second Twitch output in Aitum. Confirm YouTube starts and stops together with Twitch on the next real stream.
- **Encoder:** Advanced output mode, Apple VT H264 Hardware (`com.apple.videotoolbox.videoencoder.ave.avc`), CBR 6000 kbps, 2 s keyframe setting (recordings show about 1.9 s), 1280x720 at 30 fps, `streamEncoder.json` in the profile folder. Local recordings use the stream encoder. A 10-minute check against x264 (same scene) showed OBS CPU of about 33% of one core with VT against about 58% with x264, no skipped frames in either, and small text equally legible, so VT stays.
- **Private scenes:** both `[1080p] Screen + Side (Private)` and `[1080p] Screen + Side (Private, No Cam)` show the screen only through the `Screen Pixel Pipe` scene (a pixelate filter).
- **Plugins:** one copy of the PII mask plugin, `pii-mask-filter.plugin`. OBS on macOS loads only `.plugin` bundles, and a second `.bundle` copy caused a duplicate-registration warning, so it was removed.
- **Mic:** `RØDE Connect Stream` (the RØDE Connect app's Stream mix, carrying the RØDE Wireless GO II, 48000 Hz) is the only mic, used by `RodeConnect_intended_mic_input` in every main scene. The Jabra Mic source and the `[1080p] Screen Share (Jabra)` scene were removed; the Jabra's 16 kHz Bluetooth headset caused every reconnect seen in the logs.
- **System audio:** `[1080p] Screen + Side` takes browser audio only through the app captures `AudioCaptureChrome`, `AudioCaptureChromeBeta` and `AudioCaptureFirefox` (the Firefox one is switched off in that scene). The whole-system `System audio capture` item was removed; that source was already muted, so this changes no sound and keeps a future unmute from doubling the app captures.
  - **They stop when the display sleeps:** all four captures fail to create when OBS loads the collection with the displays asleep, and all four stop whenever the display turns off while they run. In the kept logs, each such display-off moment in `pmset -g log` has four "Stream stopped" lines in OBS's log in the same second. OBS 32.2.1 has no code that starts them again, and at the lock screen macOS turns the display off about 30 seconds after any wake. Run `scripts/obs-audio-check` at the unlocked MacBook right before going live (see `obs-audio-check` above and [PRE-STREAM.md](PRE-STREAM.md)).
- **Screen source:** `Display Capture (NO PII MASK)` is the screen in `[1080p] Screen + Side`, `Screen Share`, `Screen + Side (Muted)` and, through `Screen Pixel Pipe`, both Private scenes. It has no display set, so at each start it captures the main display, as `Display Capture RAW` does.
  - **Why no display is set:** it used to be pinned to the external TV, which mirrors the built-in display. OBS's display capture only finds displays that macOS lists as separate screens. While the TV is mirrored, off or unplugged it is often not listed, so the source failed to create at 6 of 10 starts in the kept logs, and every screen scene stayed blank until the next restart. To stream the TV while it is extended rather than mirrored, make it the main display in System Settings > Displays.
  - **Sizes:** the items are sized for the built-in display's 3456x2234 capture. The screen fills 1253x810 at the top left of the 1440x810 box in Screen + Side and Muted, and 1671x1080 in Screen Share and Screen Pixel Pipe; the Private scenes pixelate the pipe into the same 1440x810 box. A display with another resolution still renders, but its items need new scales.
  - **Plain scales:** the items use plain scales rather than a bounding box because the zoom script skips items that have one. OBS 32 reads `scale_rel` (with `scale_ref`) before `scale`, so a hand edit of the collection must change both.

## Pre-Stream Checklist

See [PRE-STREAM.md](PRE-STREAM.md).

## GitHub activity toasts

The control center polls GitHub's public events for one account (no webhooks,
no relay) and shows a push to a default branch, a merged pull request, a
release, a new issue, a star or a fork as a 6-second toast. Add
`http://localhost:7400/github-toast` as a browser source sized about
420 x 100 px at the bottom of the chat column. Only public repositories appear.

Environment for `npm start`:

- `GITHUB_USER` (required): the account to follow.
- `GITHUB_TOKEN` (optional): read-only token; raises the limit from 60 to 5000
  calls an hour. Keep it on the machine that runs the control center.
- `GITHUB_CHAT=1` (optional): also post one chat line for a release or merged
  pull request, at most one a minute, through Firebot's local API at
  `FIREBOT_URL` (default `http://127.0.0.1:7472`). Off by default. Firebot
  sends the line only while it is signed in to the streamer account and
  connected to Twitch chat; it accepts the request either way.

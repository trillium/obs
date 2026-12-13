# OBS Streaming Setup

Streaming tools, scenes, overlays, and utilities for dual-streaming to YouTube and Twitch.

## Directory Layout

```
obs/
├── go-live.py          # Post go-live announcements (Bluesky, Twitter, Discord)
├── PRE-STREAM.md       # Pre-stream checklist (grow over time)
├── firebot/            # Firebot alerts, chat commands, timer and the importer
├── scripts/            # Local CLI tools (imessage toggle, stream-mode, etc.)
├── obs-listener/       # OBS WebSocket listener (Next.js app)
├── obs-person-blur/    # Person Blur OBS filter plugin (C, CMake) and its bundle script
├── person-blur/        # Rust person-blur crate and the C API the plugin links
├── overlays/           # HTML overlays (starting-soon, be-right-back)
├── profiles/           # OBS profiles
├── scenes/             # OBS scene collections
└── GET_STREAMING_PLAN.md
```

## Tools

### `obs-person-blur` — Person Blur filter for OBS

Keeps the speaker sharp and blurs the rest of a webcam source. `obs-person-blur/scripts/build-bundle.sh` builds an ad-hoc signed `person-blur.plugin` for OBS 32 on Apple silicon. See [obs-person-blur/README.md](obs-person-blur/README.md).

### `firebot` — Alerts, Chat Commands and a Timer

Setup files and an importer for Firebot's follow/raid alerts, `!socials`, `!commands`, `!lurk`, `!rowing`, `!voice`, `!now`, `!project`, and a rotating chat timer. See [firebot/README.md](firebot/README.md).

### `obs-control-center` — the `/now` overlay

`/now` is a 440x146 browser source for the slot under the code in Screen + Side. It shows one line from `GET`/`POST /api/now` (up to 80 characters, kept in `~/.local/state/obs-control-center/now.json`, or `OCC_NOW_FILE`; POST accepts only requests that name this machine: a loopback Host, no proxy header, a loopback Origin when one is sent. That stops other machines using the LAN address and web pages in a browser, but a machine on the LAN or tailnet that forges its Host header still gets through, since the framework gives handlers no socket peer) and each agent (claude, pi, agy) as working, waiting or idle. Agent status is read server-side from the herdr web bridge (`HERDR_BRIDGE_URL`, default `http://127.0.0.1:8787`; the page shows every agent offline when it is down). A project name appears next to an agent only when it matches one of the `OCC_GITHUB_OWNER` account's public GitHub repositories (list refreshed hourly); pane text, titles, folders and branches never leave the server.

### `imessage` — Toggle iMessage for Streaming

Disables iMessage on this Mac by unregistering the `imagent` daemon via `launchctl`. Messages continue to arrive on other devices normally and will sync back when re-enabled.

```bash
imessage off      # Quit Messages.app, stop imagent daemon
imessage on       # Restart imagent daemon
imessage status   # Check if imagent is running
```

Installed to `~/bin/imessage` via symlink.

**How it works:** `launchctl bootout` fully unregisters the daemon so launchd won't respawn it (on crash, Mach port lookup, or distributed notification). `launchctl bootstrap` brings it back.

### `stream-mode` — Lean the MacBook Down for a Stream

Pauses background services before going live and resumes them afterwards, so the
machine spends its cores on OBS instead of on short-lived processes.

```bash
stream-mode on [--force] [--net]   # pause what the service list marks; save exactly what it stopped
stream-mode off                    # resume exactly the saved list; safe to run twice
stream-mode status [--net]         # mode, paused list, crew place, network, unlisted services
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
- A `freeze` pattern is matched against full command lines, so keep it out of the
  command line you run `stream-mode on` from (a scripted `bash -c` or `eval`
  that spells the pattern out would be frozen too); typed at a terminal it is safe.
- `off` bootstraps each paused job, so a `pause` job with `RunAtLoad` runs once
  at `off`; mark only jobs that are safe to run at load. Run `on` from a normal
  terminal, not from inside the crew work place (it refuses, even with `--force`).
- The real service list is private and lives only on the MacBook at
  `~/.config/obs-stream-mode/services.tsv` (label, group, action). Copy
  `scripts/stream-mode.services.example.tsv` to start one.
- `scripts/test-stream-mode` runs `on`/`off`/`reading` against a stand-in
  `launchctl`.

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

## Pre-Stream Checklist

See [PRE-STREAM.md](PRE-STREAM.md).

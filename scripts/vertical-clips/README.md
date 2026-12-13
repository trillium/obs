# vertical-clips

Save the last 60 seconds of the stream as a 1080x1920 clip for short-form video, using the [Aitum Vertical](https://github.com/Aitum/obs-vertical-canvas) OBS plugin (1.6.9, macOS universal). The vertical canvas has the webcam on top and the screen below, and it is **never streamed**: do not enable any stream output on it. Clips are saved to `~/Movies/Stream clips`.

State: the tools below are built and tested here. The MacBook steps (install, canvas, backtrack, hotkey and the soak) are **not done yet**; they wait until the MacBook can be reached from the build session. The hotkey name below is the planned binding and is confirmed after install.

## Tools

- `install-aitum-vertical` installs the unpacked `aitum-vertical.plugin` bundle and removes it again. Only when the channel is offline and OBS is quit (`--confirmed-offline`); it takes the shared stream-edit lock (`~/.local/state/stream-edits.lock`), backs up OBS's settings folder (without logs, crashes and the browser cache) to `~/Library/Application Support/obs-studio-backups/aitum-vertical-<time>` and writes `install-manifest.json` there. `rollback --backup <that folder>` removes the plugin and restores the settings. `--dry-run` shows what `install` would do.
- `check-clip CLIP.mp4` passes only when the clip is 1080x1920, decodes without errors and is 60 s long (within 5 s).
- `soak-report` judges a soak from the OBS log (lagged and skipped frame counts), CPU samples and crash reports. It passes only with no crash, 0 lagged frames and under one extra CPU core against the same scene without the backtrack.
- `python3 -I scripts/vertical-clips/test_vertical_clips.py` runs their behavior tests (needs `ffmpeg`).

## Setup on the MacBook (OBS 32.2.1)

1. Confirm the channel is offline, then take the lock and quit OBS. Install: `scripts/vertical-clips/install-aitum-vertical install --plugin <path>/aitum-vertical.plugin --confirmed-offline`.
2. In OBS, open the Aitum Vertical dock and add a 1080x1920 canvas: the webcam source on top, the screen capture below.
3. Backtrack: 60 s, Apple VT H.264 hardware encoder (as the stream uses), folder `~/Movies/Stream clips`. Leave streaming off for the canvas.
4. Bind the save-backtrack hotkey in OBS Settings > Hotkeys.

## For talon-commands

- Hotkey: **Aitum Vertical "Save backtrack"** (name confirmed in OBS Settings > Hotkeys after install), planned binding **Control+Option+C**.
- Request for Talon: say "clip" to press Control+Option+C, or call obs-websocket `TriggerHotkeyByName` with the hotkey's name from OBS. Talon says nothing back; the clip lands in `~/Movies/Stream clips`.

## Checks

1. Save a clip, then `check-clip "~/Movies/Stream clips/<clip>.mp4"`: 1080x1920 and the last 60 s.
2. Soak: record locally for 2 hours with the backtrack running while sampling OBS's CPU (`ps -o %cpu= -p $(pgrep -x OBS)` once a minute), stop the recording, then run `soak-report --log <OBS log> --cpu-samples <file> --baseline-cpu <percent> --crash-dir ~/Library/Logs/DiagnosticReports --since <start epoch>`.
3. If OBS crashes (forum reports describe crashes on long OBS 32 sessions): quit OBS, run `install-aitum-vertical rollback --backup <backup folder> --confirmed-offline`, and report it.

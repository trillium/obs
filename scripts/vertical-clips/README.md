# vertical-clips

Save the last 60 seconds of the stream as a 1080x1920 clip for short-form video, using the [Aitum Vertical](https://github.com/Aitum/obs-vertical-canvas) OBS plugin (1.6.9, macOS universal). The vertical canvas has the webcam on top and the screen below, and it is **never streamed**: do not enable any stream output on it. Clips are saved to `~/Movies/Stream clips`.

State: the tools below are built and tested here. The MacBook steps (install, canvas, backtrack, hotkey and the soak) are **not done yet**; they wait until the MacBook can be reached from the build session. 

## Tools

- `install-aitum-vertical` installs the plugin and removes it again. `--plugin` is the release's `vertical-canvas-macos-universal.pkg` (expanded with `pkgutil --expand-full` to find `vertical-canvas.plugin`) or an already unpacked bundle. Only when the channel is offline and OBS is quit (`--confirmed-offline`); it takes the shared stream-edit lock (`~/.local/state/stream-edits.lock`) unless you pass `--lock-held` after taking it yourself (it refuses if no lock exists). It backs up OBS's settings folder (without logs, crashes and the browser cache) to `~/Library/Application Support/obs-studio-backups/aitum-vertical-<time>` and writes `install-manifest.json` there. `rollback --backup <that folder>` removes the plugin and restores the settings, but first lists every file edited, added or removed since the backup (other parts' plugins, scenes, privacy settings) and refuses until you add `--allow-revert` after reading the list. `configure` (OBS quit) writes the canvas into `plugin_config/vertical-canvas/config.json`; `verify` (read-only) fails unless it shows a 1080x1920 canvas, a 60 s backtrack in `~/Movies/Stream clips` on the profile's own encoder, Control+Option+C to save, no enabled stream output, `streaming_match_main` off and no separate vertical recording. `--dry-run` shows what `install` would do.
- `check-clip CLIP.mp4` passes only when the clip is 1080x1920, decodes without errors and is 60 s long (within 5 s).
- `soak-report` judges a soak from the OBS log, CPU samples and crash reports. It passes only with a clean recording stop in the log, no lagged or skipped frames (OBS prints those lines only when above 0), no OBS crash report since the start, and under one extra CPU core against the same scene without the backtrack.
- `python3 -I scripts/vertical-clips/test_vertical_clips.py` runs their behavior tests (needs `ffmpeg`).

## Setup on the MacBook (OBS 32.2.1)

1. Confirm the channel is offline. Take the baseline first (check step 3), with the plugin not yet installed. Then take the lock (`mkdir ~/.local/state/stream-edits.lock`; it stays held until step 5), quit OBS and install: `scripts/vertical-clips/install-aitum-vertical install --plugin <path>/vertical-canvas-macos-universal.pkg --confirmed-offline --lock-held`.
2. Still with OBS quit: `scripts/vertical-clips/install-aitum-vertical configure --confirmed-offline --lock-held`. It writes the canvas settings (1080x1920, 60 s backtrack to `~/Movies/Stream clips`, Control+Option+C, never streamed) and checks them.
3. Start OBS and open Docks > Vertical and Docks > Vertical Sources (OBS 32 adds plugin docks hidden, and configure skips the plugin's first-run layout). Put the webcam source on top and the screen capture below. This is the only click left.
4. Quit OBS (Aitum writes `config.json` only on exit), run `scripts/vertical-clips/install-aitum-vertical verify` to confirm OBS kept the settings (it refuses while OBS runs), then start OBS again.
5. Release the lock: `rmdir ~/.local/state/stream-edits.lock`.

## For talon-commands

- Vendor request: obs-websocket `CallVendorRequest` with `vendorName` `aitum-vertical-canvas`, `requestType` `save_backtrack` (optional `width` and `height` pick the canvas). It answers success even when no backtrack is running: the backtrack runs only while the main stream or a recording is active, so treat the `backtrack_saved` vendor event as the confirmation that a clip landed.
- Hotkey: internal name **`VerticalCanvasDockSaveBacktrack`** (the label in OBS Settings > Hotkeys differs). For obs-websocket `TriggerHotkeyByName` use that internal name; or press Control+Option+C, which `configure` binds.
- Talon says "clip" and sends one of the two. The clip lands in `~/Movies/Stream clips`.

## Checks

1. Save a clip, then `check-clip ~/"Movies/Stream clips/<clip>.mp4"`: 1080x1920 and the last 60 s.
2. Soak: record locally for 2 hours with the backtrack running. Once a minute append the CPU of OBS plus the Apple VT helper to a file: `ps -axo %cpu=,comm= | awk '/\/OBS$|VTEncoderXPCService/ {s+=$1} END {print s+0}' >> cpu.txt`. Stop the recording, then run `soak-report --log <OBS log> --cpu-samples cpu.txt --baseline-cpu <percent> --since <start epoch>`.
3. Baseline: before setup step 1 (the backtrack starts with every recording once installed), record the same scene for 10 minutes without the plugin, sampled the same way; `--baseline-cpu` is the mean of its readings.
4. If OBS crashes (forum reports describe crashes on long OBS 32 sessions): take the lock (`mkdir ~/.local/state/stream-edits.lock`), quit OBS, run `install-aitum-vertical rollback --backup <backup folder> --confirmed-offline --lock-held`, then release it (`rmdir ~/.local/state/stream-edits.lock`) once OBS is back, and report the crash. If it lists changes made since the backup, read them first: add `--allow-revert` only when losing them is acceptable, otherwise remove just the plugin and `plugin_config/vertical-canvas` by hand.

# obs-zoom

An OBS Lua script that zooms the screen capture 2x and follows the mouse cursor. It is our own because obs-zoom-to-mouse has no licence and breaks on OBS 32, and Zoominator targets OBS 33.

- `zoom-to-cursor.lua` is the script. It reads the cursor through CoreGraphics with LuaJIT FFI (`CGEventCreate`, `CGEventGetLocation`) and uses only calls available in OBS 32.2.1.
- `zoom_geometry.lua` holds the geometry with no OBS calls. `lua scripts/obs-zoom/test_zoom_geometry.lua` checks that the zoomed picture always fills the box and never shows outside the captured screen.
- `install-obs-zoom` copies both files into OBS's `scripts/obs-zoom` folder and edits a scene collection (OBS must be quit; take the shared stream-edit lock first).

## What it does

The hotkey zooms the screen capture in the **current scene** whose source name is listed in the script's "Screen sources" setting (default `Display Capture (NO PII MASK)` and `Screen Pixel Pipe`), and only in the scenes in its "Scenes" setting (default the four [1080p] Screen + Side scenes: plain, Private, Muted and Private, No Cam). Names in both lists are separated by `|`. Other scenes, such as Screen Share where the capture fills the whole canvas, are left alone. The item is cropped to half the screen's width, in the box's 16:9 shape, centred on the cursor and scaled so it fills the 1440x810 screen box exactly (the Box settings). The view eases in over 250 ms, follows the cursor smoothly, stops at the screen edges, and eases back out when toggled off. While zoomed, the unzoomed position is kept in the item's saved settings and put back on the next load, so quitting OBS mid-zoom does not leave the scene zoomed. Switching scene while zoomed moves the zoom to the new scene's screen capture. Nothing outside the box changes.

## For talon-commands

- Hotkey name: **`obs_zoom_to_cursor.toggle`** (shown in OBS Settings > Hotkeys as "Zoom to cursor: toggle"). It is bound to **Control+Option+Z** by `install-obs-zoom`.
- Request for Talon: obs-websocket `TriggerHotkeyByName` with `{"hotkeyName": "obs_zoom_to_cursor.toggle"}`. It toggles, so say "zoom" once to zoom in and again to zoom out. Talon can instead press Control+Option+Z.

## Transitions

`install-obs-zoom` also makes the Move transition (obs-move-transition 3.2.2) the default at 300 ms and gives [1080p] Starting Soon and [1080p] Stream Ending a 300 ms Fade override. Switches into [1080p] Screen + Side (Private) and (Private, No Cam) keep an instant Cut override, so a switch that hides a window shows no transition. Install the Move plugin by copying `move-transition.plugin` from its macOS package into `~/Library/Application Support/obs-studio/plugins/`.

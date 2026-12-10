# Pre-Stream Checklist

Run through before every stream.

## Machine load

- [ ] `stream-mode on` — pause background services (add `--net` for an upload test); fix any network warning first, ideally plug in Ethernet
- [ ] `stream-mode status` — confirm mode ON and the crew place stopped
- [ ] OBS recording format is Hybrid MP4 or MOV (Settings > Output > Recording), so `!marker` chapters are written; Twitch's Store past broadcasts is on

## Notifications

- [ ] `imessage off` — disable iMessage on this Mac
- [ ] Enable Do Not Disturb (Focus mode) for remaining apps

## PII Mask

- [ ] Start daemon: `PiiMaskDaemon` (or verify already running)
- [ ] `pii diag` — confirm daemon alive, full_mask off, shm fresh
- [ ] `pii show` — review safe/masked windows, verify nothing sensitive is SHOW

## OBS

- [ ] Open OBS, verify correct scene collection is loaded
- [ ] Open the browsers the stream plays audio from (Chrome, Chrome Beta, Firefox)
- [ ] RØDE Connect app running with the Wireless GO II connected (OBS takes the mic from the `RØDE Connect Stream` device; it is the only mic)
- [ ] Check audio levels — mic peaking around -10 to -20 dB
- [ ] Verify webcam framing
- [ ] Confirm stream keys are set for all platforms
- [ ] `scripts/obs-audio-check` at the unlocked MacBook — last step before going live: wakes the display and brings back the browser and system audio captures that OBS failed to create or that stopped when the display slept; fix anything it prints as FAIL. If the display turns off during the stream, run it again after waking it.

## Announcements

- [ ] `python go-live.py --dry-run` — preview announcement
- [ ] Go live, then `python go-live.py` to post

## Post-Stream

- [ ] `stream-mode off` — resume paused services and restart the crew place
- [ ] `imessage on` — re-enable iMessage
- [ ] Disable Do Not Disturb

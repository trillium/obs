# OBS Screen Production Quality — what good looks like

Research for `task-gtmzy`. Question: what does higher production quality mean
for our OBS screens (layout, sources, overlays, audio/visual polish)?
Sources are primary: working live-coding streamer setup, OBS official docs,
overlay design guide. Each claim cites its source.

Scope (2026-09-25, per Trillium): **streaming is the focus — make the
OBS screens cleaner.** Ultra-wide recording polish is tabled, and when it
happens it lives entirely in the production suite (the video
post-production tool) with nothing reflected in OBS. Tracked as task-2c7rq.
This file and the improve phase cover the live on-air picture only.

Existing in-repo notes cover adjacent ground and are NOT repeated here:
- `video-production-best-practices.md` — recording codecs, storage, post, delivery
- `RUNBOOK-ultrawide-recording.md` — local-recording scene, encoder gotchas
- `GET_STREAMING_PLAN.md` — multistream setup phases

This file is about the **live on-air picture**: what viewers see and hear.

## 1. Layout: content first, hierarchy always

**Rule: every element must earn its place.** Ask of each source: does it help a
first-time viewer understand the stream, does it help regulars, does it stay
useful after novelty wears off? If no, remove it.
(Source: https://twitch.club/twitch-stream-overlay-guide)

**Focal-point order per scene.** For a coding scene the top three are: the
screen feed, your face, temporary alerts. Everything else sits lower.
(Source: https://twitch.club/twitch-stream-overlay-guide — "Visual style
without hierarchy")

**Component + composite scenes.** Build small reusable component scenes (audio
mix, essentials/overlays, captures, cam framings) and compose them into the
scenes viewers see. Prefix names so composites vs components are obvious at a
glance (e.g. `[SCENE]` vs `[C]`), and keep a pixelated-privacy variant of the
screen capture as a component you can swap in.
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ —
"Component and Composite Scenes", "[Capture] Pixelated screen")

**Scene variants per need, not one universal scene.** Keep alternates: cam
left vs right, cam small (to reveal content behind you), guest layout, plus
muted/private variants. Duplicating a scene for a variant is normal and cheap.
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ —
"Other scenes: coding CAMR / CAMSMALL / GUEST")

**Protect the content area.** Branding, goals, and labels go in dead space,
never over the work. Webcam placement must be tested against what it covers —
including subtitles and UI, not just code.
(Source: https://twitch.club/twitch-stream-overlay-guide — art/creative +
"overlay covers game UI or subtitles")

**Mobile check.** Watch your own VOD on a phone: is any text readable, do
alerts cover your face, do borders waste space? Most design problems show up
on mobile first.
(Source: https://twitch.club/twitch-stream-overlay-guide — "Mobile
watchability is poor", monthly-check ritual)

## 2. Overlays: restraint + consistency

**Live scene = simplest scene.** Intermission/starting/ending scenes can carry
branding, schedule, prompts. The live coding scene should carry the least.
(Source: https://twitch.club/twitch-stream-overlay-guide — "Too much
information on the live scene")

**Subtract before adding.** Remove permanent follower/sub bars, always-on goal
widgets, repeated social handles, and motion-everywhere animations. Two fonts
and a restrained palette are usually enough; keep safe spacing from edges.
(Source: https://twitch.club/twitch-stream-overlay-guide — "What many
streamers should remove")

**Shared essentials across scenes.** Alerts, chat overlay, footer, and credits
should be one shared component set so every scene stays consistent — with
per-scene positioning where needed (alerts may need different placement per
scene; keep them above the webcam so banners never cover your face).
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ —
"[C] essentials", "ordering … [Cam] Main is above [C] alerts")

**Scene transitions.** A short branded stinger between scenes reads as far
more "produced" than hard cuts, for one-time setup cost.
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ —
"Stinger")

**Design kit.** One wordmark, one primary + one secondary font, 3–5 brand
colors, cam-frame and alert variants, scene background assets. Prevents scenes
drifting apart over time.
(Source: https://twitch.club/twitch-stream-overlay-guide — design-kit
framework)

## 3. Audio: the highest-ROI quality lever

**Audio quality beats overlay graphics.** A stylish layout cannot compensate
for muddy audio; fix fundamentals (mic chain, filters, levels) before adding
visuals.
(Source: https://twitch.club/twitch-stream-overlay-guide — "Overlay used to
hide weak production basics")

**One system-audio path, never two.** A system-wide capture already carries
app audio; adding an app-scoped capture of the same signal doubles it (echo /
comb filtering). Audit routing per scene before adding sources.
(Source: this repo's `scripts/obs` header docs the trap from experience;
confirmed live 2026-09-25: `System audio capture` + `AudioCaptureFirefox`
both ON in `[1080p] Screen + Side`)

**Mic chain per source.** Noise Suppression for mild background/white noise
(OBS official filter — ineffective against loud noise, so treat it as polish,
not soundproofing), then a compressor to even out levels.
(Source: https://obsproject.com/kb/noise-suppression-filter;
https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ — compressor on
main channel)

**Ducking.** If any background music plays, sidechain-compress it against the
mic so it drops automatically while speaking.
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ —
"audio ducking")

**Mic target.** Peaks around −10 to −20 dB on the OBS meter.
(Source: this repo's `PRE-STREAM.md` checklist)

## 4. Video: clean sources, correct geometry

**Fit content to its box, never overflow.** A 16:9 screen into our 1440×1080
left box = 1440×810 letterboxed, bottom strip reserved for info overlays.
Overflow buries lower-thirds and bleeds under chat. (Source: fixed live
2026-09-25 — Display Capture was 2880×1620 at 0.75, corrected to 0.375.)

**Webcam: native resolution, matched FPS, real light.** Set resolution/FPS
explicitly (never "Device Default"), match output FPS, and light the face —
a clean well-lit cam needs less framing chrome around it.
(Source: web research summary — webcam setup guides; overlay guide: "If you
improved your audio chain… the stream may already feel more professional
without adding more graphics" / "If you upgraded your camera or lighting,
your overlay may need less visual framing")

**Encode once, cleanly.** Our path (Apple VT hardware encoder shared to both
platforms via Aitum) is already the recommended shape: one encode, two
outputs, no double-encode CPU cost, identical quality to both platforms.
(Source: this repo's `GET_STREAMING_PLAN.md` Option A)

## 5. Monitoring + maintenance

**Watch the actual output, delayed.** Keep the viewer-facing program (or Twitch
Stream Manager) visible while live — it lags OBS and is what catches
visual/framerate issues and raid timing.
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ — "How I
monitor my stream when I'm live"; OBS docks: chat, stats, activity feed)

**Captions.** A live-captions source (e.g. cloud closed-captions plugin with a
monitor dock) is both accessibility and a production-quality signal.
(Source: https://whitep4nth3r.com/blog/twitch-live-coding-setup-obs/ — "Cloud
Closed Captions")

**Maintenance cadence.** Monthly: watch a VOD on desktop + phone, remove one
stale element before adding anything. Quarterly: scene consistency, fonts,
alert volume, chat placement. Redesign only on real triggers (format change,
mobile unreadable, branding drift).
(Source: https://twitch.club/twitch-stream-overlay-guide — "Maintenance
cycle", "Signals that require updates", review checklist)

## 6. Gap analysis vs our current scenes (2026-09-25, live-verified)

1. **Unmasked display on air.** `[1080p] Screen + Side` uses `Display Capture
   (NO PII MASK)` with zero filters; PII daemon not running. Safe path exists
   (`Screen Pixel Pipe` with PIXELATE filter, used by the Private scene).
2. **Double-captured Firefox audio.** System-wide + app-scoped captures both
   ON in the live scene — echo/comb-filter risk.
3. **Geometry fixed today.** Display was 2× oversized; now 1440×810. The
   Muted variant still shows 0.75 in the scene file — likely the same accident.
4. **No shared-component structure.** Overlays are per-scene copies; drift
   risk (Private vs live already differ in item counts).
5. **No stinger transition, no captions, no ducking** (no music currently, so
   ducking is moot until there is).
6. **Webcam background-removal filter present but disabled** — either enable
   deliberately or remove to reduce confusion.

## 7. Recommended order (improve phase of task-gtmzy)

1. Privacy: get the live scene onto a masked/pixelated source path (or confirm
   explicit unmasked acceptance per stream).
2. Audio: drop the redundant Firefox capture (keep system-wide), verify mic
   filters + levels.
3. Fix Muted-scene geometry to match (likely same 0.75 accident).
4. Consolidate overlays toward shared components; align Private vs live items.
5. Add stinger + evaluate captions.
6. Adopt the monthly VOD review ritual in `SESSION-CHECKLIST.md`.

Nothing in §7 is applied — research only, per the task. Each item should be
done off-air or with explicit live approval.

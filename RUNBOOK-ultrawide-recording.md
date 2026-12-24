# Runbook — Ultrawide Local Recording (face + screen, ProRes/HEVC)

Goal: a local OBS recording scene that is **ultrawide**, with the **face cam fullscreen on the left** and the **screen on the right, side by side**, recorded in a high-quality codec to an external drive. Streaming setup must stay untouched.

This runbook is prescriptive. Follow steps in order. All values below are real and verified on this machine (2026-08-08).

---

## 0. Fixed facts (do not guess these)

| Thing | Value |
|---|---|
| OBS WebSocket URL | `ws://localhost:4455` |
| OBS WebSocket password | Never written here. OBS keeps it in `~/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json` (`server_password`); the connect helper below reads it from there. |
| Streaming profile (DO NOT MODIFY) | `Untitled` |
| Recording profile (ours) | `Local Ultrawide Rec` (folder: `Local_Ultrawide_Rec`) |
| Recording scene | `Local Ultrawide Rec` |
| Face cam device (FaceTime HD) | `47B4B64B-7067-4B9C-AD2B-AE273A71F4B5` |
| Mic input source | `RodeConnect_intended_mic_input` |
| Screen source (clean, no mask) | `Display Capture RAW` |
| Screen source WITH privacy mask (leave alone) | `Display Capture CLEAR` (has `pii_mask_filter`) |
| ProRes HW encoder id | `com.apple.videotoolbox.videoencoder.appleproreshw.422` |
| HEVC HW encoder id | `com.apple.videotoolbox.videoencoder.ave.hevc` |
| H264 HW encoder id | `com.apple.videotoolbox.videoencoder.ave.avc` |
| External drive | `/Volumes/TESLADRIVE` (exFAT, ~466 GB free, **~37 MB/s write**) |
| Canvas | `3440 x 1440` @ `60` fps |

Profile config path: `~/Library/Application Support/obs-studio/basic/profiles/<folder>/`

---

## 1. Environment setup (once)

```bash
cd "$CLAUDE_JOB_DIR/tmp"   # or any scratch dir
npm init -y >/dev/null 2>&1
npm install obs-websocket-js
which ffprobe || brew install ffmpeg   # needed to verify recordings
```

Helper to connect (every script starts like this):
```js
import OBSWebSocket from 'obs-websocket-js';
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
const OBS_PW = JSON.parse(readFileSync(`${homedir()}/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json`, 'utf8')).server_password;
const obs = new OBSWebSocket();
await obs.connect('ws://localhost:4455', OBS_PW);
```

---

## 2. CRITICAL GOTCHAS (read before touching anything)

1. **Changing canvas resolution drops the WebSocket connection.** `SetVideoSettings` reinitializes OBS video and the ws call never returns ("unsettled top-level await"). This is expected. Wrap calls in a timeout and reconnect. The change still applies — verify with a fresh connection.

2. **Output/encoder settings are cached in memory.** After `SetProfileParameter` for output mode/encoder, OBS keeps recording with the OLD settings until config is reloaded. **Force reload by cycling the profile:** switch to `Untitled`, then back to `Local Ultrawide Rec`.

3. **`recordEncoder.json` gets clobbered on profile switch-away.** OBS writes in-memory encoder settings back to the *active* profile's `recordEncoder.json` when you switch away from it. So to hand-edit encoder bitrate: (a) switch AWAY to `Untitled` first, (b) write the file into `Local_Ultrawide_Rec/`, (c) switch BACK (OBS reads your file).

4. **The default HEVC/ProRes bitrate is garbage (4 Mbps).** You MUST set bitrate explicitly via `recordEncoder.json`, or footage looks blocky.

5. **Never remove the `pii_mask_filter` from `Display Capture CLEAR`.** That source is used in the streaming `Full Screen` scene for privacy. Use the separate `Display Capture RAW` source for recording.

6. **Filters live on the SOURCE, not the scene item.** A filter applied to a source affects every scene using it. To get an unfiltered version, make a new source.

7. **Always test-record 4s and `ffprobe` the file** to confirm codec + bitrate before trusting settings.

---

## 3. Build the profile + canvas

Run this. Expect a disconnect on `SetVideoSettings` — that's fine.

```js
const PROFILE='Local Ultrawide Rec', CW=3440, CH=1440;
const vs = await obs.call('GetVideoSettings');
const { profiles } = await obs.call('GetProfileList');
if (!profiles.includes(PROFILE)) await obs.call('CreateProfile', { profileName: PROFILE });
await obs.call('SetCurrentProfile', { profileName: PROFILE });
try {
  await Promise.race([
    obs.call('SetVideoSettings', { baseWidth:CW, baseHeight:CH, outputWidth:CW, outputHeight:CH,
      fpsNumerator: vs.fpsNumerator, fpsDenominator: vs.fpsDenominator }),
    new Promise((_,x)=>setTimeout(()=>x(new Error('expected-drop')),3000))
  ]);
} catch(e){ /* expected ws drop */ }
```
Verify (fresh connection): `GetVideoSettings` → `3440x1440`, `GetProfileList` → current `Local Ultrawide Rec`, and `Untitled` still present.

---

## 4. Build the scene (face left, screen right)

```js
const SCENE='Local Ultrawide Rec', CW=3440, CH=1440, HALF=CW/2, align=5; // 5 = top-left

// scene (idempotent: clear existing items)
const { scenes } = await obs.call('GetSceneList');
if (!scenes.find(s=>s.sceneName===SCENE)) await obs.call('CreateScene',{sceneName:SCENE});
for (const it of (await obs.call('GetSceneItemList',{sceneName:SCENE})).sceneItems)
  await obs.call('RemoveSceneItem',{sceneName:SCENE, sceneItemId:it.sceneItemId});

// FACE: dedicated FaceTime input @720p, left half, cropped to fill (fullscreen face)
const FACE='FaceCam_Rec';
const inputs=(await obs.call('GetInputList')).inputs.map(i=>i.inputName);
let faceId;
if (inputs.includes(FACE)) faceId=(await obs.call('CreateSceneItem',{sceneName:SCENE,sourceName:FACE})).sceneItemId;
else faceId=(await obs.call('CreateInput',{sceneName:SCENE,inputName:FACE,inputKind:'macos-avcapture',
  inputSettings:{device:'47B4B64B-7067-4B9C-AD2B-AE273A71F4B5',device_name:'FaceTime HD Camera',
    preset:'AVCaptureSessionPreset1920x1080'}})).sceneItemId;   // 1080p = max for built-in FaceTime HD
// 1920x1080 -> crop to 1290x1080 (aspect 1720:1440), scale x1.3333 -> 1720x1440
await obs.call('SetSceneItemTransform',{sceneName:SCENE,sceneItemId:faceId,sceneItemTransform:{
  positionX:0,positionY:0,scaleX:1440/1080,scaleY:1440/1080,cropLeft:315,cropRight:315,cropTop:0,cropBottom:0,
  alignment:align,boundsType:'OBS_BOUNDS_NONE',rotation:0}});
// NOTE: built-in cam is 16:9 only (max 1920x1080) — no vertical/portrait option; we crop sides to fill the tall box.
// For higher quality / auto-framing, use iPhone via Continuity Camera (appears as a device when nearby+unlocked).

// SCREEN: clean capture (no PII mask), right half, fit (fully visible, letterboxed)
const SCREEN='Display Capture RAW';
const clr=await obs.call('GetInputSettings',{inputName:'Display Capture CLEAR'}); // match display
if (!inputs.includes(SCREEN))
  await obs.call('CreateInput',{sceneName:SCENE,inputName:SCREEN,inputKind:'display_capture',inputSettings:clr.inputSettings});
else await obs.call('CreateSceneItem',{sceneName:SCENE,sourceName:SCREEN});
const sId=(await obs.call('GetSceneItemList',{sceneName:SCENE})).sceneItems.find(i=>i.sourceName===SCREEN).sceneItemId;
const st=await obs.call('GetSceneItemTransform',{sceneName:SCENE,sceneItemId:sId});
const sw=st.sceneItemTransform.sourceWidth, sh=st.sceneItemTransform.sourceHeight;
const scale=Math.min(HALF/sw,CH/sh), w=sw*scale, h=sh*scale;
await obs.call('SetSceneItemTransform',{sceneName:SCENE,sceneItemId:sId,sceneItemTransform:{
  positionX:HALF+(HALF-w)/2, positionY:(CH-h)/2, scaleX:scale, scaleY:scale,
  cropLeft:0,cropRight:0,cropTop:0,cropBottom:0, alignment:align, boundsType:'OBS_BOUNDS_NONE', rotation:0}});

// AUDIO: Rode mic + Desktop Audio (screen sounds), added to scene + unmuted
for (const a of ['RodeConnect_intended_mic_input','Desktop Audio']) {
  try { await obs.call('CreateSceneItem',{sceneName:SCENE,sourceName:a}); } catch(e){}
  try { await obs.call('SetInputMute',{inputName:a,inputMuted:false}); } catch(e){}
}
await obs.call('SetCurrentProgramScene',{sceneName:SCENE});
```

**Optional — remove screen black bars (crop to fill instead of fit):** change the screen transform to crop the source to the 1720:1440 aspect and scale to fill `1720x1440` at `positionX:HALF`. This loses a sliver of top/bottom screen content. Default is fit (bars kept).

---

## 5. Choose the recording codec

Set output mode + encoder + container + path via `SetProfileParameter`, then **reload (Section 6)**.

```js
const set=(c,n,v)=>obs.call('SetProfileParameter',{parameterCategory:c,parameterName:n,parameterValue:v});
await set('Output','Mode','Advanced');
await set('AdvOut','RecType','Standard');
await set('AdvOut','RecFormat2','mov');
await set('AdvOut','RecRescale','false');
await set('AdvOut','RecFilePath','/Volumes/TESLADRIVE');   // external drive
// pick ONE encoder:
await set('AdvOut','RecEncoder','com.apple.videotoolbox.videoencoder.ave.hevc');           // HEVC (recommended for slow drive)
// await set('AdvOut','RecEncoder','com.apple.videotoolbox.videoencoder.appleproreshw.422'); // ProRes (needs fast drive)
```

### Codec decision (based on drive write speed — see Section 8)

| Codec | Write rate @1440p60 | 5 min | Needs drive ≥ | Notes |
|---|---|---|---|---|
| ProRes 422 | ~88 MB/s | ~26.5 GB | ~120 MB/s | Full quality, edit-native, huge |
| ProRes 422 @30 | ~44 MB/s | ~13 GB | ~60 MB/s | |
| **HEVC 80 Mbps @60** | **~9 MB/s** | **~2.7 GB** | **~15 MB/s** | Near-lossless, fits slow drives |
| HEVC default | ~0.5 MB/s (4 Mbps) | ~0.16 GB | — | **Looks terrible — never use** |

TESLADRIVE = 37 MB/s → **HEVC only** (ProRes will drop frames). A fast USB-3 SSD → ProRes OK.

### Set the HEVC bitrate (REQUIRED — do not skip)

Default is 4 Mbps. To set 80 Mbps CBR, hand-write `recordEncoder.json` using the switch-away trick (Gotcha #3):

```bash
node oneshot.mjs switch "Untitled"                      # make our profile INACTIVE first
PDIR="$HOME/Library/Application Support/obs-studio/basic/profiles/Local_Ultrawide_Rec"
cat > "$PDIR/recordEncoder.json" <<'JSON'
{
    "bitrate": 80000,
    "rate_control": "CBR",
    "profile": "main",
    "bframes": true,
    "keyint_sec": 2
}
JSON
node oneshot.mjs switch "Local Ultrawide Rec"           # switch back -> reads our file
```

For ProRes, no bitrate is needed (fixed by the codec); skip the json step.

---

## 6. Reload config (MANDATORY after Section 5)

`oneshot.mjs` (one action per process, tolerates ws drops):
```js
import OBSWebSocket from 'obs-websocket-js';
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
const OBS_PW = JSON.parse(readFileSync(`${homedir()}/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json`, 'utf8')).server_password;
const [,,action,arg]=process.argv;
const obs=new OBSWebSocket();
const T=(p,ms)=>Promise.race([p,new Promise((_,x)=>setTimeout(()=>x(new Error('timeout')),ms))]);
try{
  await obs.connect('ws://localhost:4455',OBS_PW);
  if(action==='switch'){try{await T(obs.call('SetCurrentProfile',{profileName:arg}),3000);}catch(e){}; console.log('switched ->',arg);}
  if(action==='verify'){
    const m=await obs.call('GetProfileParameter',{parameterCategory:'Output',parameterName:'Mode'});
    const e=await obs.call('GetProfileParameter',{parameterCategory:'AdvOut',parameterName:'RecEncoder'});
    const p=await obs.call('GetProfileList');
    console.log('profile:',p.currentProfileName,'| Mode:',m.parameterValue,'| RecEncoder:',e.parameterValue);
  }
  await T(obs.disconnect(),1000).catch(()=>{});
}catch(e){console.log(action,'conn issue:',e.message);}
process.exit(0);
```
```bash
node oneshot.mjs switch "Untitled"
node oneshot.mjs switch "Local Ultrawide Rec"
node oneshot.mjs verify   # confirm Mode=Advanced and the encoder you chose
```

---

## 7. Verify with a real test recording (ALWAYS)

`testrec.mjs`:
```js
import OBSWebSocket from 'obs-websocket-js';
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
const OBS_PW = JSON.parse(readFileSync(`${homedir()}/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json`, 'utf8')).server_password;
const obs=new OBSWebSocket();
await obs.connect('ws://localhost:4455',OBS_PW);
await obs.call('StartRecord');
await new Promise(r=>setTimeout(r,4500));
const s=await obs.call('StopRecord');
console.log('saved:', s.outputPath);
await obs.disconnect();
```
```bash
node testrec.mjs
F=$(ls -t /Volumes/TESLADRIVE/*.mov | head -1)
ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,profile,width,height,r_frame_rate,bit_rate -of default=noprint_wrappers=1 "$F"
rm -f "$F"   # clean up test clip
```
PASS = codec matches your choice (`hevc`/`prores`), `3440x1440`, `60/1`, and bitrate is what you set (~72–80 Mbps for HEVC 80 CBR). If codec/bitrate is wrong → you skipped the reload (Section 6) or the recordEncoder.json write (Section 5).

---

## 8. Drive speed check (before relying on any external)

```bash
# filesystem (exFAT good, FAT32 = 4GB file cap = bad):
/sbin/mount | grep -i tesladrive
# write benchmark (needs sandbox disabled):
T=/Volumes/TESLADRIVE/.speedtest.bin
S=$(python3 -c 'import time;print(time.time())'); dd if=/dev/zero of="$T" bs=1m count=400 2>/dev/null; sync
E=$(python3 -c 'import time;print(time.time())'); python3 -c "d=$E-$S;print(f'{400/d:.1f} MB/s')"; rm -f "$T"
```
Compare result to the "Needs drive ≥" column in Section 5. ~37 MB/s ≈ USB 2.0 / slow flash → HEVC only. If a supposed SSD reads ~37 MB/s, suspect a USB 2.0 cable/hub (use a USB-3 data cable directly into the Mac).

---

## 9. Record

1. In OBS, confirm active scene = `Local Ultrawide Rec` and profile = `Local Ultrawide Rec`.
2. Click **Start Recording** (or `obs.call('StartRecord')`).
3. Files save to `/Volumes/TESLADRIVE`.
4. **Stop Recording** when done.

HEVC 80 Mbps: ~2.7 GB / 5 min, ~33 GB / hour. 466 GB free ≈ ~14 hours.

---

## 10. Return to streaming

Switch **Profile → Untitled** (OBS top menu bar, or `SetCurrentProfile`). Restores 720p canvas and streaming scenes. Our recording profile/scene stay saved for next time.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| ws call hangs / "unsettled await" | canvas change dropped connection | expected; reconnect and verify (Gotcha #1) |
| Recording still old codec/bitrate | config not reloaded | cycle profile (Section 6) |
| HEVC/ProRes at 4 Mbps, blocky | default encoder bitrate | write `recordEncoder.json` (Section 5) |
| recordEncoder.json changes ignored | file clobbered on switch-away | switch AWAY, write file, switch back (Gotcha #3) |
| Screen half is blurred/obscured | using `Display Capture CLEAR` (has PII mask) | use `Display Capture RAW` instead |
| Dropped frames while recording | drive too slow for codec | HEVC instead of ProRes, or faster SSD |
| ws won't connect (1006) | OBS restarting after canvas change / crashed | wait, check `pgrep -x OBS` and `nc -z localhost 4455`, retry |
| No camera detected | USB 2.0 / charge-only cable | USB-3 data cable direct to Mac; `system_profiler SPUSBDataType` |

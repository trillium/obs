# Video Production Best Practices: Small-Scale Shop Reference

*Covers: OBS recording, storage/backup, post-production, transcription, delivery, and engagement analysis*
*Context: 3440×1440 ultrawide, HEVC, external drive workflow*

---

## 1. OBS Recording Settings

### Format: Fragmented MOV — not standard MOV

**The core problem:** Standard MOV requires a finalization step that writes the index at the end of the file. If OBS crashes, the drive is ejected, or power dies, the file is unrecoverable or partially corrupted.

**Fragmented MOV** writes self-contained fragments throughout recording. Any fragment written before an interruption is intact and playable. Zero file size difference from standard MOV.

**Current setting (already applied):**
```
Profile: Local Ultrawide Rec
Recording Format: fragmented_mov
Path: /Volumes/TESLADRIVE
```

> This is the only change needed — same codec, same quality, same file size. The difference is purely in how the index is written.

---

### Codec: HEVC (H.265) via Apple VideoToolbox

At 3440×1440, HEVC is the right call. H.264 at this resolution requires extreme bitrates.

**Recommended OBS encoder settings for HEVC local recording:**

| Setting | Value |
|---------|-------|
| Encoder | Apple VideoToolbox HEVC (hardware, fast, low CPU) |
| Rate Control | CQP (Constant Quantizer) |
| CQ Level | 18–22 (lower = better quality, larger file) |
| Keyframe Interval | 2 seconds |

**Why CQP:** Targets quality, not a bitrate bucket. Static screen content stays small; motion gets the bits it needs.

**Rough file sizes at CQP 20, 3440×1440 @ 30fps:**
- Mostly static screen content: ~8–15 GB/hour
- Talking head + screen: ~12–25 GB/hour

---

### Audio settings

| Setting | Value |
|---------|-------|
| Audio Encoder | AAC (CoreAudio) |
| Bitrate | 320 kbps |
| Sample Rate | 48 kHz |
| Channels | Stereo |

**Tip:** Record mic on Track 1, desktop audio on Track 2 (OBS → Settings → Output → Recording → enable multi-track). Lets you process each independently in post.

---

## 2. Storage & Backup Strategy

### The external drive constraint

Recording directly to an external drive is workable with fragmented MOV — the format is now crash-safe. The remaining risk is physical: cable disconnect, drive failure, accidental ejection.

**Mitigations:**
- Use a USB-C cable with a locking connector or route the cable so it can't be kicked
- After stopping a recording: **wait 30 seconds** before ejecting or unplugging
- Eject via the menu — never yank the cable

### Folder Structure

```
/Volumes/TESLADRIVE/
├── RAW/                          ← original captures, never delete
│   └── YYYY-MM/
│       └── YYYY-MM-DD_slug_NNN.mov
├── transcripts/                  ← .srt, .txt, .json, .vtt from Whisper
├── exports/                      ← final compressed delivery files
└── ARCHIVE/                      ← completed projects, cold storage
```

### Naming Convention

```
YYYY-MM-DD_project-slug_NNN.ext
```

- Date first — lexicographic = chronological
- Kebab-case — no spaces, no special characters
- Zero-padded sequence for multi-part recordings
- Never use `final`, `final2` — use dates + sequence numbers

### Backup

| Tier | What | When |
|------|------|------|
| Hot | TESLADRIVE (originals) | Always |
| Cold | Cloud or second external | Weekly |

**Cloud options:**
- **Backblaze B2** — ~$6/TB/month, S3-compatible, integrates with rclone
- `rclone sync /Volumes/TESLADRIVE/RAW b2:my-bucket/RAW --progress`

**Drive health:** Run `smartctl -a /dev/diskX` monthly. Replace drives every 3–4 years proactively.

---

## 3. Post-Production Workflow

### Editing Order

1. Extract clean audio: `ffmpeg -i input.mov -vn -acodec pcm_s16le audio_raw.wav`
2. Audio cleanup (see below)
3. Rough cut in NLE
4. Color grade if needed
5. Export

### NLE Recommendations

- **DaVinci Resolve** (free) — best color grading, handles HEVC natively
- **CapCut Desktop** — fast for simple cuts, AI captions built-in

For ultrawide 3440×1440 → 16:9 delivery, crop to 2560×1440 inside the NLE or let YouTube letterbox.

### Audio Cleanup

- **Adobe Podcast Enhance** (free web) — excellent noise removal, faster than real-time
- **Audacity + noise reduction** — free, manual:
  1. Select 1 second of pure noise
  2. Effects → Noise Reduction → Get Noise Profile
  3. Select all → Effects → Noise Reduction → apply at 12–18 dB

**Target levels for YouTube/web:**
- LUFS: –14 LUFS integrated
- True Peak: –1 dBTP maximum

```bash
# Check current levels
ffmpeg -i audio.wav -filter:a loudnorm=print_format=json -f null -

# Normalize
ffmpeg -i audio.wav -filter:a loudnorm=I=-14:TP=-1:LRA=11 output_normalized.wav
```

---

## 4. Transcription

### Whisper (local, free, excellent)

```bash
whisper my_video.mov --model turbo --language en --output_format all --output_dir ./transcripts/
```

| Model | Speed | Accuracy |
|-------|-------|----------|
| `turbo` | ~8x realtime | Best for English — use this |
| `large-v3` | 1x realtime | Most accurate, slow |

Outputs: `.txt`, `.srt`, `.vtt`, `.tsv`, `.json`

**Upload `.srt` to YouTube** → Studio → Subtitles → Add → Upload file. Gives you searchable captions.

### WhisperX — word-level timestamps + speaker diarization

```bash
pip install whisperx
whisperx my_video.mov --model large-v2 --diarize --hf_token YOUR_HF_TOKEN
```

Adds: word-level timestamps, who said what.

---

## 5. Delivery & Compression

### YouTube 1440p from 3440×1440 source

```bash
ffmpeg -i input.mov \
  -vf "crop=2560:1440:440:0" \
  -c:v libx264 \
  -preset slow \
  -crf 18 \
  -profile:v high \
  -pix_fmt yuv420p \
  -movflags +faststart \
  -c:a aac \
  -b:a 384k \
  -ar 48000 \
  output_youtube.mp4
```

- `crop=2560:1440:440:0` — centers 16:9 crop from ultrawide
- `-crf 18` — high quality; use 20–23 for smaller files
- `-movflags +faststart` — enables browser streaming before full download

### Proxy workflow for editing

HEVC at 3440×1440 is slow to scrub. Generate proxies:

```bash
ffmpeg -i input.mov -c:v libx264 -crf 28 -preset ultrafast -vf "scale=1720:720" proxy.mp4
```

Edit with proxy, relink to original for export. DaVinci Resolve handles this natively.

---

## 6. Engagement Analysis from Transcripts

### Scoring script (Python) — run against Whisper JSON output

```python
import json
import re

def score_segments(whisper_json_path):
    with open(whisper_json_path) as f:
        data = json.load(f)

    results = []
    for seg in data['segments']:
        duration = seg['end'] - seg['start']
        text = seg['text'].strip()
        words = len(text.split())
        wps = words / duration if duration > 0 else 0
        fillers = len(re.findall(r'\b(um|uh|like|so|you know|kind of)\b', text, re.I))
        filler_ratio = fillers / words if words > 0 else 0
        energy_words = ['important', 'critical', 'key', 'crucial', 'never',
                        'always', 'the reason', 'the point is', 'here is']
        energy_score = sum(1 for w in energy_words if w in text.lower())
        punctuation_boost = 1 if text.endswith('?') or text.endswith('!') else 0
        score = (wps * 2) + (energy_score * 3) + (punctuation_boost * 2) - (filler_ratio * 5)
        results.append({
            'start': seg['start'], 'end': seg['end'], 'text': text,
            'wps': round(wps, 2), 'filler_ratio': round(filler_ratio, 2),
            'energy_score': energy_score, 'composite_score': round(score, 2)
        })

    results.sort(key=lambda x: x['composite_score'], reverse=True)
    return results

segments = score_segments('transcript.json')
print("Top 5 high-energy segments:")
for s in segments[:5]:
    t = int(s['start'])
    print(f"  [{t//60}:{t%60:02d}] score={s['composite_score']} — {s['text'][:80]}")
```

### Auto-generate YouTube chapter markers

```python
def generate_chapters(segments, top_n=8):
    chapters = []
    last_chapter_time = -60
    for seg in sorted(segments, key=lambda x: x['composite_score'], reverse=True):
        if seg['start'] - last_chapter_time > 30:
            chapters.append(seg)
            last_chapter_time = seg['start']
        if len(chapters) >= top_n:
            break
    chapters.sort(key=lambda x: x['start'])
    print("0:00 Introduction")
    for ch in chapters:
        t = int(ch['start'])
        print(f"{t//60}:{t%60:02d} {ch['text'][:50].strip()}")
```

---

## Quick-Reference Checklist

**Before recording:**
- [ ] OBS format: fragmented_mov (already set)
- [ ] Multi-track audio enabled (mic Track 1, desktop Track 2)
- [ ] CQP rate control, level 18–22

**After recording:**
- [ ] Stop recording, wait 30 seconds before unplugging anything
- [ ] Write companion `.txt` note with topic, duration, any issues

**Before editing:**
- [ ] Extract audio to WAV
- [ ] Run noise reduction
- [ ] Normalize to –14 LUFS

**Before export:**
- [ ] Run Whisper → save `.srt` and `.json` to transcripts/
- [ ] Score engagement segments
- [ ] Render H.264 CRF 18, faststart flag

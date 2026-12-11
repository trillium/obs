#!/usr/bin/env -S uv run --with websocket-client python
"""Record a raw (unfiltered) clip of the Webcam source, with a guided calibration, for offline scoring.

Run it only when the person who will be filmed is ready: it starts OBS recording.

    eval/capture.py [--source Webcam] [--out-dir ~/data/person-blur-eval/clips]
                    [--countdown 15] [--empty 6] [--still 6] [--rowing 40] [--dry-run]

What it does, in order (and always undoes on the way out, even on Ctrl-C):
  1. Refuses if OBS is already recording or streaming (so it never cuts into a live session).
  2. Builds a temporary scene holding only the Webcam, fitted to the canvas, and switches to it.
     Recording captures the program output, so this is what makes the clip the raw camera.
  3. Turns the Webcam's Person Blur and Background Removal filters off, remembering their state.
  4. Counts down so you can step out of frame, then StartRecord, then speaks the phases:
       empty  -- nobody in frame (this becomes the background reference)
       still  -- sit in place at the oar
       rowing -- row, moving back and forth in frame
  5. StopRecord, restores the filters and scene, deletes the temporary scene.
  6. Moves the file to <out-dir>/<timestamp>/clip.<ext>, writes clip.phases.json next to it and
     prints the path, ready for:  person-blur-eval --clip <that path> --out <dir>

--dry-run connects and checks everything but starts nothing (no scene, filter or recording change).
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from obs_ws import Obs, ObsError  # noqa: E402

TEMP_SCENE = "zz-person-blur-eval-capture"
FILTER_KINDS = ("person_blur_filter", "background_removal", "background_removal_filter")


def say(text, voice=True):
    print(f">> {text}", flush=True)
    if voice and shutil.which("say"):
        subprocess.Popen(["say", text])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="Webcam", help="name of the camera source (default Webcam)")
    ap.add_argument("--out-dir", default=os.path.expanduser("~/data/person-blur-eval/clips"))
    ap.add_argument("--countdown", type=float, default=15, help="seconds to get out of frame before recording starts")
    ap.add_argument("--empty", type=float, default=6, help="seconds of empty room")
    ap.add_argument("--still", type=float, default=6, help="seconds sitting still")
    ap.add_argument("--rowing", type=float, default=40, help="seconds of rowing")
    ap.add_argument("--no-voice", action="store_true", help="print the cues instead of speaking them")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    voice = not args.no_voice

    obs = Obs()
    try:
        ver = obs.call("GetVersion")
        rec = obs.call("GetRecordStatus")
        stream = obs.call("GetStreamStatus")
        print(f"OBS {ver['obsVersion']} connected; recording={rec['outputActive']} streaming={stream['outputActive']}")
        if rec["outputActive"] or stream["outputActive"]:
            sys.exit("refusing: OBS is already recording or streaming. Stop that first.")
        inputs = {i["inputName"] for i in obs.call("GetInputList")["inputs"]}
        if args.source not in inputs:
            sys.exit(f"no source named {args.source!r}; have: {sorted(inputs)}")
        filters = [f for f in obs.call("GetSourceFilterList", {"sourceName": args.source})["filters"]
                   if f["filterKind"] in FILTER_KINDS]
        video = obs.call("GetVideoSettings")
        total = args.empty + args.still + args.rowing
        print(f"canvas {video['baseWidth']}x{video['baseHeight']} -> output {video['outputWidth']}x{video['outputHeight']} "
              f"@ {video['fpsNumerator'] / video['fpsDenominator']:.0f} fps")
        print("filters to switch off during capture: " + (", ".join(f"{f['filterName']} (on={f['filterEnabled']})" for f in filters) or "none"))
        print(f"plan: countdown {args.countdown:.0f}s, empty {args.empty:.0f}s, still {args.still:.0f}s, rowing {args.rowing:.0f}s = {total:.0f}s recorded")
        if args.dry_run:
            print("dry run: nothing changed.")
            return
        capture(obs, args, filters, video, voice)
    finally:
        obs.close()


def capture(obs, args, filters, video, voice):
    prev_scene = obs.call("GetCurrentProgramScene")["sceneName"]
    prev_filters = {f["filterName"]: f["filterEnabled"] for f in filters}
    made_scene = False
    recording = False
    result = None
    try:
        obs.call("CreateScene", {"sceneName": TEMP_SCENE}, ok_codes=(601,))
        made_scene = True
        item = obs.call("CreateSceneItem", {"sceneName": TEMP_SCENE, "sourceName": args.source})["sceneItemId"]
        obs.call("SetSceneItemTransform", {"sceneName": TEMP_SCENE, "sceneItemId": item, "sceneItemTransform": {
            "boundsType": "OBS_BOUNDS_SCALE_INNER",
            "boundsWidth": video["baseWidth"], "boundsHeight": video["baseHeight"],
            "positionX": video["baseWidth"] / 2, "positionY": video["baseHeight"] / 2,
            "alignment": 0, "boundsAlignment": 0,
            "cropLeft": 0, "cropRight": 0, "cropTop": 0, "cropBottom": 0,
            "rotation": 0, "scaleX": 1, "scaleY": 1,
        }})
        for f in filters:
            obs.call("SetSourceFilterEnabled", {"sourceName": args.source, "filterName": f["filterName"], "filterEnabled": False})
        obs.call("SetCurrentProgramScene", {"sceneName": TEMP_SCENE})

        say("Get out of frame. Recording starts soon.", voice)
        end = time.time() + args.countdown
        while (left := end - time.time()) > 0:
            if left <= 5 and int(left) != int(left + 1):
                print(f"   {int(left) + 1}...", flush=True)
            time.sleep(min(1.0, left))

        obs.call("StartRecord")
        started = obs.wait_event("RecordStateChanged", lambda d: d["outputState"] == "OBS_WEBSOCKET_OUTPUT_STARTED", 15)
        recording = True
        stamps = []

        def now():
            return obs.call("GetRecordStatus")["outputDuration"] / 1000.0

        def phase(name, secs, cue):
            t = now()
            stamps.append({"name": name, "start": t})
            say(cue, voice)
            time.sleep(secs)
            stamps[-1]["end_planned"] = t + secs

        phase("empty", args.empty, "Stay out of frame.")
        phase("still", args.still, "Step in and sit still.")
        phase("rowing", args.rowing, "Row.")
        end_t = now()
        say("Done. Stopping.", voice)
        stop = obs.call("StopRecord")
        recording = False
        out_path = stop.get("outputPath") or started.get("outputPath")
        if not out_path:
            raise ObsError("StopRecord gave no outputPath")
        for i, p in enumerate(stamps):
            p["end"] = stamps[i + 1]["start"] if i + 1 < len(stamps) else end_t
            p.pop("end_planned")
        result = (out_path, stamps)
    finally:
        if recording:
            try:
                obs.call("StopRecord")
            except Exception as e:  # noqa: BLE001
                print(f"WARNING: could not stop the recording: {e}", file=sys.stderr)
        for name, was_on in prev_filters.items():
            try:
                obs.call("SetSourceFilterEnabled", {"sourceName": args.source, "filterName": name, "filterEnabled": was_on})
            except Exception as e:  # noqa: BLE001
                print(f"WARNING: could not restore filter {name!r}: {e}", file=sys.stderr)
        try:
            obs.call("SetCurrentProgramScene", {"sceneName": prev_scene})
            if made_scene:
                obs.call("RemoveScene", {"sceneName": TEMP_SCENE})
        except Exception as e:  # noqa: BLE001
            print(f"WARNING: could not restore the scene {prev_scene!r}: {e}", file=sys.stderr)

    out_path, stamps = result
    time.sleep(1.0)  # let OBS finish writing the file
    dest = Path(args.out_dir) / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    clip = dest / ("clip" + Path(out_path).suffix)
    shutil.move(out_path, clip)
    (dest / "clip.phases.json").write_text(json.dumps({"phases": stamps, "margin_s": 0.75}, indent=2))
    print(f"CLIP {clip}")
    print(f"PHASES {dest / 'clip.phases.json'}")


if __name__ == "__main__":
    main()

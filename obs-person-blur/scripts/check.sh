#!/bin/sh
# Checks the built bundle against a real OBS release's libobs (OpenGL), headless.
#   check.sh stills OBS.app    stills 90 and 390 of the test clip: plugin output vs the crate's CPU backend
#   check.sh live OBS.app      the clip through a media source: mask follows the speaker, settings change mid-run, filter removed
#   check.sh solid OBS.app     solid background: only the person shows, on stills seconds apart of a moving speaker
#   check.sh bench OBS.app     OBS frame render time with the filter off and on, on a 1080p copy of the clip
# Needs dist/person-blur.plugin (build-bundle.sh), person-blur/assets (fetch-assets.sh) and ffmpeg.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
root=$(dirname "$here")
mode=${1:?usage: check.sh stills|solid|bench|live OBS.app}
obs_app=${2:?usage: check.sh stills|solid|bench|live OBS.app}
plugin="$here/dist/person-blur.plugin"
assets="$root/person-blur/assets"
work="$here/build/check"
mkdir -p "$work"

sh "$here/harness/build.sh" "$obs_app" "$work/pb-harness"
(cd "$root/person-blur" && cargo build --release --no-default-features --example still_reference)
ref="$root/person-blur/target/release/examples/still_reference"
harness() { "$work/pb-harness" --obs-app "$obs_app" --plugin "$plugin" "$@"; }

case "$mode" in
stills)
  # Tolerance, in 8-bit levels per channel: the crate's own GPU-vs-CPU bound (backend_parity.rs),
  # because the plugin's GPU path has the same 16-bit and bilinear-weight precision limits.
  max=2
  mean=0.1
  for n in 90 390; do
    ffmpeg -v error -y -i "$assets/speaker-720p30.mp4" -vf "select=eq(n\,$n)" -vframes 1 "$work/still$n.png"
    ffmpeg -v error -y -i "$work/still$n.png" "$work/still$n.ppm"
    "$ref" render "$work/still$n.ppm" "$work/cpu$n.ppm" --frames 20 --model "$assets/selfie_segmentation_landscape.onnx"
    harness still --input "$work/still$n.png" --out "$work/plugin$n.ppm" --frames 20 >/dev/null
    printf 'still %s plugin vs CPU backend: ' "$n"
    "$ref" compare "$work/plugin$n.ppm" "$work/cpu$n.ppm" --max "$max" --mean "$mean"
    # The control: the same comparison against the unblurred still must fail, or it proves nothing.
    if "$ref" compare "$work/plugin$n.ppm" "$work/still$n.ppm" --max "$max" --mean "$mean" >/dev/null 2>&1; then
      echo "control failed: the plugin output is within tolerance of the unblurred still" >&2
      exit 1
    fi
  done
  ;;
solid)
  # Black, then a colour that is neither the room's nor black. Frames 1.5 s apart: the speaker moves.
  failed=0
  # The last two push frame 150 sideways by 200 px, as a rower moving across the frame.
  for spec in 30:0 90:0 150:0 210:0 270:0 330:0 390:0 150:200 150:-200; do
    n=${spec%:*}
    dx=${spec#*:}
    case "$dx" in
    0) shift_vf=null ;;
    -*) shift_vf="crop=iw+($dx):ih:-($dx):0,pad=iw-($dx):ih:0:0" ;;
    *) shift_vf="crop=iw-$dx:ih:0:0,pad=iw+$dx:ih:$dx:0" ;;
    esac
    n=$n$([ "$dx" = 0 ] || echo "x$dx")
    ffmpeg -v error -y -i "$assets/speaker-720p30.mp4" -vf "select=eq(n\,${spec%:*}),$shift_vf" -vframes 1 "$work/still$n.png"
    ffmpeg -v error -y -i "$work/still$n.png" "$work/still$n.ppm"
    harness still --input "$work/still$n.png" --out "$work/mask$n.ppm" --frames 20 --set debug_view=2 >/dev/null
    for rgb in "0 0 0" "255 0 255"; do
      # OBS colours are ABGR integers.
      set -- $rgb
      abgr=$(( 0xFF000000 | ($3 << 16) | ($2 << 8) | $1 ))
      harness still --input "$work/still$n.png" --out "$work/solid$n.ppm" --frames 20 \
        --set background_mode=1 --set background_color=$abgr >/dev/null
      printf 'frame %s colour %s: ' "$n" "$rgb"
      uv run --quiet --with numpy python -I "$here/scripts/solid_check.py" "$work/still$n.ppm" "$work/solid$n.ppm" "$work/mask$n.ppm" $rgb || failed=1
    done
  done
  exit "$failed"
  ;;
bench)
  clip="$work/clip-1080p30.mp4"
  [ -f "$clip" ] || ffmpeg -v error -y -i "$assets/speaker-720p30.mp4" -vf scale=1920:1080:flags=lanczos \
    -an -c:v libx264 -preset medium -crf 16 -pix_fmt yuv420p -movflags +faststart "$clip"
  harness bench --input "$clip" --width 1920 --height 1080 --seconds 20 --no-filter | grep bench
  harness bench --input "$clip" --width 1920 --height 1080 --seconds 20 | grep bench
  harness bench --input "$clip" --width 1920 --height 1080 --seconds 20 --set mask_timing=1 | grep bench
  ;;
live)
  clip="$assets/speaker-720p30.mp4"
  failed=0
  for variant in "" "--set background_mode=1" "--set background_mode=1 --set mask_timing=1" "--set every_n_frames=2" "--set every_n_frames=2 --set mask_timing=1" "--items 2"; do
    echo "== live $variant"
    # Under plain sh a pipe hides the harness's status, so keep the output and its status apart.
    status=0
    # shellcheck disable=SC2086
    out=$(harness live --input "$clip" --set debug_view=2 $variant) || status=$?
    printf '%s\n' "$out" | grep -E '^(captures|change|filter removed|live|FAIL)' || true
    [ "$status" -eq 0 ] || failed=1
  done
  exit "$failed"
  ;;
*) echo "unknown mode $mode" >&2; exit 1 ;;
esac

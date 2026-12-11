#!/bin/sh
# Builds the Linux Person Blur plugin and lays it out as an OBS user plugin:
#   dist-linux/person-blur/bin/64bit/person-blur.so
#   dist-linux/person-blur/data/{effects,locale,models,licenses}
# With --install, copies it to ~/.config/obs-studio/plugins/person-blur (restart OBS afterwards;
# the script refuses while OBS is streaming or recording). Needs cargo, cmake, a C compiler,
# pkg-config, curl and the installed OBS development headers (Arch: obs-studio ships them).
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
root=$(dirname "$here")
build="$here/build-linux"
dist="$here/dist-linux/person-blur"
mkdir -p "$build"

sh "$root/person-blur/scripts/fetch-assets.sh" --model-only "$build/assets"
(cd "$root/person-blur" && cargo build --release -p person-blur-capi)
cmake -S "$here/linux" -B "$build/cmake" -DCMAKE_BUILD_TYPE=Release \
  -DPERSON_BLUR_CAPI_DIR="$root/person-blur/target/release"
cmake --build "$build/cmake"

rm -rf "$dist"
mkdir -p "$dist/bin/64bit" "$dist/data/models" "$dist/data/licenses"
cp "$build/cmake/person-blur.so" "$dist/bin/64bit/"
cp -R "$here/data/." "$dist/data/"
cp "$build/assets/selfie_segmentation_landscape.onnx" "$dist/data/models/"
cp "$build/assets/APACHE-2.0.txt" "$dist/data/licenses/"
echo "built $dist"

if [ "${1:-}" = "--install" ]; then
  if pgrep -x obs >/dev/null && pgrep -af 'obs' | grep -q -- '--startstreaming\|--startrecording'; then
    echo "OBS is streaming or recording; not installing" >&2; exit 1
  fi
  dest="$HOME/.config/obs-studio/plugins/person-blur"
  rm -rf "$dest"; mkdir -p "$(dirname "$dest")"; cp -R "$dist" "$dest"
  echo "installed $dest (restart OBS to load it)"
fi

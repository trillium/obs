#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DAEMON_DIR="$PROJECT_ROOT/pii_mask/daemon/daemon_swift"
BINARY="$DAEMON_DIR/.build/debug/PiiMaskDaemon"

# Build if binary missing or sources newer
if [[ ! -x "$BINARY" ]] || find "$DAEMON_DIR/Sources" -newer "$BINARY" -print -quit | grep -q .; then
    echo "Building pii-mask-daemon..."
    (cd "$DAEMON_DIR" && swift build)
fi

echo "Starting pii-mask-daemon (pid $$)"
exec "$BINARY"

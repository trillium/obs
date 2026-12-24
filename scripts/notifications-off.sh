#!/usr/bin/env bash
set -euo pipefail

# Kill macOS Notification Center for the current session.
# The persistent disable (launchctl disable gui/$UID/com.apple.notificationcenterui[.agent])
# is set once and survives reboots, but the running agent keeps respawning until
# next login. This script kills the live processes so banners stop appearing now.
#
# SIP blocks `launchctl bootout` of system agents, so killall is the only path
# without a logout. Each killall may need to run a few times — launchd respawns
# on the gap, but with `disable` set the respawn rate decays fast.

ensure_disabled() {
    local label="$1"
    if ! launchctl print-disabled "gui/$(id -u)" 2>/dev/null \
        | grep -q "\"$label\" => disabled"; then
        echo "  enabling persistent disable for $label"
        launchctl disable "gui/$(id -u)/$label" || true
    fi
}

echo "Verifying persistent disable…"
ensure_disabled com.apple.notificationcenterui
ensure_disabled com.apple.notificationcenterui.agent

echo "Killing live NotificationCenter processes…"
killall -9 NotificationCenter 2>/dev/null || true
killall -9 UserNotificationCenter 2>/dev/null || true

sleep 1
if pgrep -fl NotificationCenter >/dev/null; then
    echo "  (still respawning — log out + back in for permanent stop this session)"
    pgrep -fl NotificationCenter
else
    echo "  dead."
fi

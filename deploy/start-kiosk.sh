#!/usr/bin/env bash
#
# start-kiosk.sh
# Waits for the Flask backend to come up, then launches Chromium full-screen
# in kiosk mode pointed at the local dashboard. Intended to be run *inside* the
# `cage` Wayland compositor (see deploy/home-dashboard-kiosk.service), but works
# under a normal desktop session too if you just want to test it.
#
set -euo pipefail

BASE="http://127.0.0.1:5000"
# ?kiosk=1 tells the page it is the wall display (so it hides the mouse pointer);
# a development browser opens the plain URL and keeps its cursor.
URL="$BASE/?kiosk=1"

# Wait (up to ~60s) for the backend's health probe before opening the browser,
# so the first paint is never a "connection refused" page.
for _ in $(seq 1 60); do
  if curl -sf "$BASE/healthz" >/dev/null 2>&1; then break; fi
  sleep 1
done

# Raspberry Pi OS ships the browser as either `chromium-browser` or `chromium`.
CHROMIUM="$(command -v chromium-browser || command -v chromium || true)"
if [ -z "$CHROMIUM" ]; then
  echo "Chromium not found (install chromium-browser)." >&2
  exit 1
fi

# A fresh profile dir keeps kiosk state clean across reboots.
PROFILE="${HOME}/.cache/home-dashboard-chromium"
mkdir -p "$PROFILE"

# No --window-size: under cage the kiosk fills the panel's native resolution,
# so this works on any screen (the UI is fully responsive) with no edits here.
exec "$CHROMIUM" \
  --kiosk "$URL" \
  --user-data-dir="$PROFILE" \
  --ozone-platform=wayland \
  --start-fullscreen \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-pinch \
  --overscroll-history-navigation=0 \
  --disable-features=TranslateUI,Translate \
  --check-for-update-interval=31536000 \
  --autoplay-policy=no-user-gesture-required \
  --hide-scrollbars

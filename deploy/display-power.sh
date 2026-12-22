#!/usr/bin/env bash
# =============================================================================
# display-power.sh  --  blank / unblank the kiosk screen to save power
# -----------------------------------------------------------------------------
# The panel is driven by cage (a wlroots Wayland compositor) on the full KMS
# driver, so `vcgencmd display_power` is a no-op here -- the display must be
# turned off through the compositor's output-power protocol. This uses
# wlr-randr (preferred) or wlopm, whichever the compositor supports.
#
# Usage:   display-power.sh off | on
# Driven by the pi user's crontab (see README "Power schedule"): off at 23:00,
# on at 07:00. Runs as the pi user so it can reach cage's Wayland socket.
#
# Requires one of:  sudo apt install -y wlr-randr   (or wlopm)
# =============================================================================
set -u

ACTION="${1:-}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

# Locate cage's Wayland socket if the environment doesn't already name it.
if [ -z "${WAYLAND_DISPLAY:-}" ]; then
  for s in "$XDG_RUNTIME_DIR"/wayland-*; do
    case "$s" in *.lock) continue ;; esac
    if [ -S "$s" ]; then WAYLAND_DISPLAY="$(basename "$s")"; break; fi
  done
fi
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"

log() { logger -t display-power "$*" 2>/dev/null || true; echo "display-power: $*"; }

turn() { # $1 = on|off
  # Preferred: wlr-randr (wlr-output-management)
  if command -v wlr-randr >/dev/null 2>&1; then
    local out
    out="$(wlr-randr 2>/dev/null | awk 'NF && $1 !~ /^ / {print $1; exit}')"
    if [ -n "$out" ] && wlr-randr --output "$out" --"$1" 2>/dev/null; then
      return 0
    fi
  fi
  # Fallback: wlopm (wlr-output-power-management)
  if command -v wlopm >/dev/null 2>&1; then
    if wlopm --"$1" '*' 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

case "$ACTION" in
  off) if turn off; then log "display off"; else log "FAILED to turn display off (install wlr-randr or wlopm)"; exit 1; fi ;;
  on)  if turn on;  then log "display on";  else log "FAILED to turn display on (install wlr-randr or wlopm)";  exit 1; fi ;;
  *)   echo "usage: $0 on|off" >&2; exit 2 ;;
esac

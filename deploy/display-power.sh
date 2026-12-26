#!/usr/bin/env bash
# =============================================================================
# display-power.sh  --  blank / unblank the kiosk screen to save power
# -----------------------------------------------------------------------------
# The panel is driven by cage (a wlroots Wayland compositor) on the full KMS
# driver, so `vcgencmd display_power` is a no-op here -- the display must be
# turned off through the compositor's output-power protocol. This uses
# wlr-randr (preferred) or wlopm, whichever the compositor supports.
#
# Staying off needs a guard. A few seconds after losing the picture, this panel
# goes to sleep and briefly drops its HDMI connection. cage sees that as a newly
# plugged-in screen and switches it back on. So `off` leaves a small background
# guard running that switches it off again at once, before the panel has woken
# up (a slower reply only starts the cycle again). `on` ends the guard.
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

STATE="$XDG_RUNTIME_DIR/display-power.guard"  # id of the guard in charge, if any
GUARD_HOURS=16                                # a guard never outlives this

# Point at cage's Wayland socket. Looked up on every call, because a kiosk
# restart during the night can change it.
find_socket() {
  local s
  for s in "$XDG_RUNTIME_DIR"/wayland-*; do
    case "$s" in *.lock) continue ;; esac
    if [ -S "$s" ]; then export WAYLAND_DISPLAY="${s##*/}"; return; fi
  done
  export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
}

log() { logger -t display-power "$*" 2>/dev/null || true; echo "display-power: $*"; }

turn() { # $1 = on|off
  find_socket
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

lit() { # is any HDMI output on, according to the kernel?
  local f state
  for f in /sys/class/drm/card*-HDMI-*/enabled; do
    state=""
    read -r state 2>/dev/null < "$f"
    [ "$state" = enabled ] && return 0
  done
  return 1
}

# The lock keeps `on` and the guard from acting at the same moment, so the guard
# can never switch the screen off just after `on` has switched it on.
in_charge() {
  local id=""
  read -r id 2>/dev/null < "$STATE"
  [ "$id" = "$1" ]
}

guard() { # $1 = this guard's id
  local quick=$((SECONDS + 20)) stop=$((SECONDS + GUARD_HOURS * 3600)) count=0
  while [ "$SECONDS" -lt "$stop" ] && in_charge "$1"; do
    if lit; then
      exec 9>"$STATE.lock"; flock 9
      if in_charge "$1" && turn off; then
        count=$((count + 1))
        # Say so, but don't fill the log if something keeps waking the screen.
        [ "$count" -le 10 ] && log "screen came back on; switched it off again (#$count)"
        quick=$((SECONDS + 20))
      fi
      exec 9>&-
    fi
    # Look often just after switching off, when the panel reconnects.
    if [ "$SECONDS" -lt "$quick" ]; then sleep 0.05; else sleep 1; fi
  done
}

screen_off() {
  local id="$$-$(date +%s)"
  exec 9>"$STATE.lock"; flock 9
  echo "$id" > "$STATE"
  if ! turn off; then rm -f "$STATE"; return 1; fi
  exec 9>&-
  setsid "$0" guard "$id" </dev/null >/dev/null 2>&1 &
  sleep 10   # long enough for the panel to have tried to come back
  in_charge "$id" || exit 0   # someone has turned the screen on since
  ! lit
}

screen_on() {
  exec 9>"$STATE.lock"; flock 9
  rm -f "$STATE"
  # Try a few times: the panel may be mid-reconnect, and nothing else will turn
  # it on until tomorrow.
  local try
  for try in 1 2 3 4 5; do
    turn on && return 0
    sleep 1
  done
  return 1
}

case "$ACTION" in
  guard) guard "${2:?}" ;;
  off) if screen_off; then log "display off"; else log "FAILED to keep the display off"; exit 1; fi ;;
  on)  if screen_on; then log "display on"; else log "FAILED to turn display on (install wlr-randr or wlopm)"; exit 1; fi ;;
  *)   echo "usage: $0 on|off" >&2; exit 2 ;;
esac

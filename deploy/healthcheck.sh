#!/usr/bin/env bash
#
# healthcheck.sh
# -----------------------------------------------------------------------------
# Self-healing watchdog for the Flask backend. systemd's Restart=always only
# catches a process that *exits*; this catches one that is alive but wedged --
# i.e. no longer answering /healthz. Run about once a minute by
# home-dashboard-watchdog.timer.
#
# After THRESHOLD consecutive failed checks it restarts home-dashboard.service
# (directly when run as root, otherwise via the scoped passwordless sudo rule in
# deploy/sudoers-home-dashboard). A single miss -- e.g. the brief gap during a
# normal deploy restart -- is tolerated; only a sustained outage acts.
#
# Safe to run by hand for testing:  bash deploy/healthcheck.sh
# -----------------------------------------------------------------------------
set -uo pipefail

URL="http://127.0.0.1:5000/healthz"
SERVICE="home-dashboard.service"
THRESHOLD=3
# systemd provides RUNTIME_DIRECTORY (see the unit); fall back for manual runs.
if [ "$(id -u)" -eq 0 ]; then FALLBACK=/run; else FALLBACK="${XDG_RUNTIME_DIR:-/tmp}"; fi
STATE="${RUNTIME_DIRECTORY:-$FALLBACK}/home-dashboard-watchdog.fails"

# Healthy: clear any failure streak and we're done.
if curl -fsS --max-time 5 "$URL" >/dev/null 2>&1; then
  rm -f "$STATE"
  exit 0
fi

# Unhealthy: bump the consecutive-failure counter.
n=0
[ -f "$STATE" ] && n=$(cat "$STATE" 2>/dev/null || echo 0)
case "$n" in ''|*[!0-9]*) n=0 ;; esac
n=$((n + 1))
echo "$n" > "$STATE" 2>/dev/null || true
logger -t home-dashboard-watchdog "healthz check failed (${n}/${THRESHOLD})" 2>/dev/null || true

if [ "$n" -ge "$THRESHOLD" ]; then
  logger -t home-dashboard-watchdog "restarting ${SERVICE} after ${n} consecutive failures" 2>/dev/null || true
  if [ "$(id -u)" -eq 0 ]; then
    systemctl restart "$SERVICE"
  else
    sudo -n systemctl restart "$SERVICE"
  fi
  rm -f "$STATE"
fi

#!/usr/bin/env bash
#
# install-watchdog.sh
# -----------------------------------------------------------------------------
# Installs + enables the backend health watchdog (a oneshot service run every
# minute by a timer) on an existing deployment, without re-running the full
# setup.sh. Idempotent. Run once as root:
#
#   sudo bash ~/home-dashboard/deploy/install-watchdog.sh
# -----------------------------------------------------------------------------
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "This installs systemd units; run it as root:" >&2
  echo "  sudo bash ~/home-dashboard/deploy/install-watchdog.sh" >&2
  exit 1
fi

APPDIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="$(stat -c '%U' "$APPDIR")"
chmod +x "$APPDIR/deploy/healthcheck.sh"

for unit in home-dashboard-watchdog.service home-dashboard-watchdog.timer; do
  sed -e "s#__APPDIR__#${APPDIR}#g" -e "s#__USER__#${RUN_USER}#g" \
    "$APPDIR/deploy/$unit" > "/etc/systemd/system/$unit"
  echo "    installed /etc/systemd/system/$unit"
done

systemctl daemon-reload
systemctl enable --now home-dashboard-watchdog.timer

echo
echo "==> Watchdog enabled. It checks /healthz every ~60s and restarts the"
echo "    backend after 3 consecutive failures. Next runs:"
systemctl list-timers home-dashboard-watchdog.timer --no-pager | head -2

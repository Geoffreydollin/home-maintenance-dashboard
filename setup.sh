#!/usr/bin/env bash
#
# setup.sh -- one-shot installer for the Home Maintenance Dashboard on a
# fresh-ish Raspberry Pi OS (Bookworm or later, 64-bit recommended).
#
# What it does:
#   1. Installs system packages (Chromium, cage kiosk compositor, Python venv)
#   2. Creates a Python virtualenv and installs Flask
#   3. Installs and enables two systemd services:
#        - home-dashboard.service        (the Flask backend)
#        - home-dashboard-kiosk.service  (cage + Chromium full-screen)
#
# Re-running it is safe (idempotent): it just re-templates and re-enables.
#
# Usage:   cd into the repo, then:  ./setup.sh
#
set -euo pipefail

APPDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_USER="${SUDO_USER:-$USER}"

echo "==> App directory : $APPDIR"
echo "==> Kiosk user    : $RUN_USER"

# --------------------------------------------------------------------------- #
# 1. System packages
# --------------------------------------------------------------------------- #
echo "==> Installing system packages (needs sudo)..."
sudo apt-get update
# chromium / chromium-browser naming varies by image; install whichever exists.
CHROMIUM_PKG="chromium-browser"
if ! apt-cache show chromium-browser >/dev/null 2>&1; then
  CHROMIUM_PKG="chromium"
fi
sudo apt-get install -y \
  "$CHROMIUM_PKG" \
  cage \
  python3 \
  python3-venv \
  python3-pip \
  curl

# --------------------------------------------------------------------------- #
# 2. Python virtualenv
# --------------------------------------------------------------------------- #
echo "==> Creating virtualenv and installing dependencies..."
if [ ! -d "$APPDIR/.venv" ]; then
  python3 -m venv "$APPDIR/.venv"
fi
"$APPDIR/.venv/bin/pip" install --upgrade pip >/dev/null
"$APPDIR/.venv/bin/pip" install -r "$APPDIR/requirements.txt"

# --------------------------------------------------------------------------- #
# 3. systemd services
# --------------------------------------------------------------------------- #
echo "==> Installing systemd services..."
chmod +x "$APPDIR/deploy/start-kiosk.sh" "$APPDIR/deploy/backup.sh" "$APPDIR/deploy/healthcheck.sh"

install_unit() {
  local src="$1" dest="/etc/systemd/system/$1"
  sed -e "s#__APPDIR__#${APPDIR}#g" \
      -e "s#__USER__#${RUN_USER}#g" \
      "$APPDIR/deploy/$src" | sudo tee "$dest" >/dev/null
  echo "    installed $dest"
}
install_unit "home-dashboard.service"
install_unit "home-dashboard-kiosk.service"
install_unit "home-dashboard-backup.service"
install_unit "home-dashboard-backup.timer"
install_unit "home-dashboard-watchdog.service"
install_unit "home-dashboard-watchdog.timer"

sudo systemctl daemon-reload
sudo systemctl enable --now home-dashboard.service
sudo systemctl enable home-dashboard-kiosk.service
sudo systemctl enable --now home-dashboard-backup.timer
sudo systemctl enable --now home-dashboard-watchdog.timer

# --------------------------------------------------------------------------- #
# 4. Keep the screen awake (disable console blanking)
# --------------------------------------------------------------------------- #
echo "==> Disabling screen blanking so the kiosk never goes dark..."
CMDLINE="/boot/firmware/cmdline.txt"
[ -f "$CMDLINE" ] || CMDLINE="/boot/cmdline.txt"   # pre-Bookworm path fallback
if [ -f "$CMDLINE" ] && ! grep -q "consoleblank=0" "$CMDLINE"; then
  # cmdline.txt must stay a single line: append to the end of it.
  sudo sed -i '1 s/$/ consoleblank=0/' "$CMDLINE"
  echo "    added consoleblank=0 to $CMDLINE (takes effect after reboot)"
else
  echo "    console blanking already disabled (or cmdline.txt not found)"
fi

# Make sure the Pi boots to a console (not the desktop) so cage owns tty1.
echo "==> Setting boot target to console (cage provides the display)..."
sudo systemctl set-default multi-user.target

# --------------------------------------------------------------------------- #
# 5. Scope passwordless sudo to just this project's services
# --------------------------------------------------------------------------- #
# Raspberry Pi OS ships "<user> ALL=(ALL) NOPASSWD:ALL", so anything running as
# the kiosk user is instantly root. Narrow that to only the systemctl commands
# the dashboard needs. Done last so the rest of setup still had full sudo.
echo "==> Scoping passwordless sudo to the dashboard's services..."
SUDOERS_DST="/etc/sudoers.d/home-dashboard"
sed -e "s#__USER__#${RUN_USER}#g" "$APPDIR/deploy/sudoers-home-dashboard" \
  | sudo tee "$SUDOERS_DST" >/dev/null
sudo chmod 0440 "$SUDOERS_DST"
if sudo visudo -c >/dev/null; then
  BLANKET="/etc/sudoers.d/010-pi-nopasswd"
  # Only disable the blanket rule if the account has a usable password (status
  # "P"), so a scoping mistake can never lock you out of sudo entirely.
  if [ -f "$BLANKET" ] && sudo passwd -S "$RUN_USER" 2>/dev/null | grep -q " P "; then
    sudo mv "$BLANKET" "/root/$(basename "$BLANKET").disabled"
    echo "    scoped sudo installed; blanket NOPASSWD rule disabled"
    echo "    (backup at /root/$(basename "$BLANKET").disabled -- restore to revert)"
  else
    echo "    scoped sudo installed alongside the existing blanket rule."
    echo "    Leaving the blanket rule in place: set a password for '${RUN_USER}'"
    echo "    (sudo passwd ${RUN_USER}), then re-run setup.sh to fully scope it."
  fi
else
  echo "    sudoers validation FAILED -- removing the scoped file, no change made." >&2
  sudo rm -f "$SUDOERS_DST"
fi

echo
echo "============================================================"
echo " Setup complete."
echo "   Backend:  systemctl status home-dashboard.service"
echo "   Kiosk:    systemctl status home-dashboard-kiosk.service"
echo "   Backups:  systemctl status home-dashboard-backup.timer"
echo
echo " Off-device backups (optional but recommended):"
echo "   cp deploy/backup.conf.example deploy/backup.conf"
echo "   # then set BACKUP_REMOTE to a PRIVATE git repo and add a deploy key."
echo
echo " Reboot to launch the kiosk:   sudo reboot"
echo "============================================================"

#!/usr/bin/env bash
#
# backup.sh -- snapshot data/tasks.json (home-maintenance state),
# data/family.json (chores, shopping list, dinners), data/equipment.json (what's
# in the house, its cost and service history) and data/home_facts.json.
#
# Two layers, both optional-friendly:
#   1. LOCAL  -- timestamped copies under $BACKUP_DIR/history, pruned to the
#                most recent $KEEP. Always runs. Survives an app/SD-card glitch.
#   2. GIT    -- if $BACKUP_REMOTE is set, also commit the snapshot to a private
#                git repo and push it, so a copy lives OFF the Pi. Best-effort:
#                a failed push (e.g. Wi-Fi down) never fails the local backup.
#
# Config lives in deploy/backup.conf (gitignored, copy from backup.conf.example).
# Run by home-dashboard-backup.timer (daily) or by hand:  deploy/backup.sh
#
set -euo pipefail

APPDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# SECURITY: back up ONLY the files named here: tasks.json, family.json,
# equipment.json and home_facts.json. Never add data/eero_token.json (an
# account-equivalent credential),
# data/calendar_config.json (secret calendar links) or data/network_devices.json
# (personal MAC/IP inventory) -- the git layer below pushes whatever lands in
# $BACKUP_DIR to a remote, and a credential pushed to any remote is a credential
# leaked. The token is cheap to recreate with eero_login.py; the device store
# self-rebuilds.
NAMES=(tasks family equipment home_facts)     # data/<name>.json

# ---- Defaults (overridable in deploy/backup.conf) ------------------------- #
BACKUP_DIR="${HOME}/home-dashboard-backups"
KEEP=60
BACKUP_REMOTE=""        # e.g. git@github.com:you/home-dashboard-backups.git
GIT_NAME="home-dashboard backup"
GIT_EMAIL="backup@localhost"

CONF="$APPDIR/deploy/backup.conf"
# shellcheck disable=SC1090
[ -f "$CONF" ] && . "$CONF"

stamp="$(date +%Y%m%d-%H%M%S)"

# ---- 1. Local snapshot ---------------------------------------------------- #
saved=0
for name in "${NAMES[@]}"; do
  src="$APPDIR/data/$name.json"
  # Only tasks.json exists before someone uses the other apps.
  [ -f "$src" ] || continue
  mkdir -p "$BACKUP_DIR/history"
  cp "$src" "$BACKUP_DIR/history/$name-$stamp.json"
  # Stable "latest" copy for convenience.
  cp "$src" "$BACKUP_DIR/$name.json"
  saved=$((saved + 1))

  # Prune to the newest $KEEP snapshots of this file.
  ls -1t "$BACKUP_DIR"/history/"$name"-*.json \
    | tail -n +"$((KEEP + 1))" \
    | xargs -r rm -f --

  echo "backup: local snapshot $name-$stamp.json ($(ls -1 "$BACKUP_DIR"/history/"$name"-*.json | wc -l) kept)"
done

if [ "$saved" -eq 0 ]; then
  echo "backup: no data files yet in $APPDIR/data -- nothing to back up." >&2
  exit 0
fi

# ---- 2. Off-device git push (optional, best-effort) ----------------------- #
if [ -n "$BACKUP_REMOTE" ]; then
  if ! command -v git >/dev/null 2>&1; then
    echo "backup: git not installed; skipping off-device push." >&2
    exit 0
  fi

  if [ ! -d "$BACKUP_DIR/.git" ]; then
    git -C "$BACKUP_DIR" init -q
    git -C "$BACKUP_DIR" remote add origin "$BACKUP_REMOTE" 2>/dev/null \
      || git -C "$BACKUP_DIR" remote set-url origin "$BACKUP_REMOTE"
  fi
  git -C "$BACKUP_DIR" config user.name  "$GIT_NAME"
  git -C "$BACKUP_DIR" config user.email "$GIT_EMAIL"

  git -C "$BACKUP_DIR" add -A
  if git -C "$BACKUP_DIR" diff --cached --quiet; then
    echo "backup: no changes since last snapshot; nothing to push."
    exit 0
  fi
  git -C "$BACKUP_DIR" commit -q -m "Backup $stamp"

  branch="$(git -C "$BACKUP_DIR" symbolic-ref --short HEAD 2>/dev/null || echo main)"
  if git -C "$BACKUP_DIR" push -q -u origin "$branch"; then
    echo "backup: pushed to $BACKUP_REMOTE ($branch)"
  else
    echo "backup: push failed (offline?); snapshot is committed locally and will go up next run." >&2
  fi
fi

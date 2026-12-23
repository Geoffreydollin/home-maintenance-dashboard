#!/usr/bin/env bash
#
# harden-samba.sh
# -----------------------------------------------------------------------------
# Locks the Pi's Samba down to ONLY the dashboard-photos share.
#
# A default Samba install also ships the [homes], [printers] and [print$]
# shares. [homes] in particular re-exports the whole of /home/pi to the pi
# SMB account over the LAN -- including data/eero_token.json (as sensitive as
# an account password) and your task/network data -- which defeats the point
# of a photos-only share. This script:
#   * disables the [homes], [printers] and [print$] shares,
#   * refuses unknown users instead of mapping them to a guest,
#   * closes the legacy NetBIOS ports (serves modern SMB on 445 only).
#
# It leaves [dashboard-photos] and your SMB password untouched.
#
# Idempotent: it always re-derives the hardened config from a one-time pristine
# backup (smb.conf.pre-harden.bak), so running it repeatedly is safe and gives
# the same result. (Re-running therefore also discards any *manual* edits you
# made to smb.conf after the first run -- edit this script instead if you need
# to change something permanently.)
#
# Run once, as root:   sudo bash ~/home-dashboard/deploy/harden-samba.sh
# -----------------------------------------------------------------------------
set -euo pipefail

CONF=/etc/samba/smb.conf

if [ "$(id -u)" -ne 0 ]; then
  echo "This edits ${CONF}; run it as root:" >&2
  echo "  sudo bash ~/home-dashboard/deploy/harden-samba.sh" >&2
  exit 1
fi
if [ ! -r "$CONF" ]; then
  echo "No ${CONF} found -- is Samba installed? Run setup-photos-share.sh first." >&2
  exit 1
fi

# One-time pristine backup. Every run re-derives the hardened file FROM this
# backup, so the transform always sees an un-commented starting point.
BAK="${CONF}.pre-harden.bak"
if [ ! -f "$BAK" ]; then
  cp -a "$CONF" "$BAK"
  echo "==> Backed up ${CONF} -> ${BAK}"
else
  echo "==> Using existing pristine backup ${BAK}"
fi

echo "==> Rewriting ${CONF} (photos-only, hardened globals)..."
python3 - "$BAK" "$CONF" <<'PY'
import re, sys

src, dst = sys.argv[1], sys.argv[2]
with open(src) as f:
    lines = f.readlines()

# Shares to switch off (matched case-insensitively on the section header).
DISABLE = {"[homes]", "[printers]", "[print$]"}

# Global settings to enforce. Present-but-different values are replaced in
# place; missing ones are injected right after the [global] header.
GLOBAL = [
    ("map to guest", "Never"),
    ("usershare allow guests", "No"),
    ("disable netbios", "Yes"),
    ("smb ports", "445"),
]
global_keys = {k for k, _ in GLOBAL}

def header(line):
    m = re.match(r"^\s*\[(.+?)\]\s*$", line)
    return "[" + m.group(1).strip() + "]" if m else None

out = []
in_global = False
disabling = False
seen = set()

for raw in lines:
    hdr = header(raw)
    if hdr is not None:
        key = hdr.lower()
        in_global = (key == "[global]")
        disabling = key in DISABLE
        if disabling:
            out.append("# [hardened: share disabled] " + raw.lstrip())
        else:
            out.append(raw)
        continue

    if disabling:
        # Comment out every line of a disabled share until the next header.
        if raw.strip() and not raw.lstrip().startswith("#"):
            out.append("#" + raw)
        else:
            out.append(raw)
        continue

    if in_global:
        m = re.match(r"^\s*([A-Za-z][A-Za-z0-9 ]*?)\s*=\s*(.*)$", raw)
        if m and m.group(1).strip().lower() in global_keys:
            k = m.group(1).strip().lower()
            val = dict(GLOBAL)[k]
            seen.add(k)
            out.append("\t%s = %s\n" % (k, val))
            continue

    out.append(raw)

# Inject any enforced globals that weren't already present, right after [global].
missing = [(k, v) for k, v in GLOBAL if k not in seen]
if missing:
    final, injected = [], False
    for raw in out:
        final.append(raw)
        if not injected and re.match(r"^\s*\[global\]\s*$", raw, re.I):
            final.append("\t# --- dashboard photos hardening ---\n")
            for k, v in missing:
                final.append("\t%s = %s\n" % (k, v))
            injected = True
    out = final

with open(dst, "w") as f:
    f.writelines(out)
PY

echo "==> Validating config..."
if ! testparm -s "$CONF" >/dev/null 2>/tmp/harden-testparm.err; then
  echo "!! testparm rejected the new config. Restoring backup." >&2
  cat /tmp/harden-testparm.err >&2 || true
  cp -a "$BAK" "$CONF"
  rm -f /tmp/harden-testparm.err
  exit 1
fi
rm -f /tmp/harden-testparm.err

# NetBIOS is now disabled in smbd; stop/disable nmbd so it isn't left serving
# the legacy name-service ports (UDP 137/138) on its own. The share is reached
# by IP, so name browsing isn't needed. Done unconditionally -- a no-op if nmbd
# isn't installed. (Note: don't guard this with `... | grep -q` under pipefail;
# grep closing the pipe early makes the producer SIGPIPE and the guard misfire.)
echo "==> Disabling nmbd (legacy NetBIOS name service)..."
systemctl disable --now nmbd.service >/dev/null 2>&1 || true

echo "==> Restarting smbd..."
systemctl restart smbd

echo
echo "==> Done. Shares now exported:"
testparm -s "$CONF" 2>/dev/null | grep -E '^\[' | grep -vi '\[global\]' || echo "  (none besides [global]?)"
echo
echo "Your photos share is unchanged:  \\\\<pi-ip>\\dashboard-photos  (user: pi)"
echo "To undo everything:  sudo cp ${BAK} ${CONF} && sudo systemctl restart smbd"

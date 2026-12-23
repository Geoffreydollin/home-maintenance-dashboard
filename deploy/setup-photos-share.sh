#!/usr/bin/env bash
# =============================================================================
# setup-photos-share.sh  --  expose data/photos/ as a Samba share
# -----------------------------------------------------------------------------
# Lets you drag photos onto the kiosk from your Mac/PC/phone: the folder shows
# up as a network drive. Photos appear as the Home overview's ambient
# background. The dashboard itself stays bound to localhost -- only this folder
# is shared, and the share requires the pi user's Samba password.
#
# Run once, as root:   sudo bash deploy/setup-photos-share.sh
# Afterwards set the share password:   sudo smbpasswd -a pi
#
# Connect from another device:
#   macOS    Finder > Go > Connect to Server > smb://<pi-ip>/dashboard-photos
#   Windows  File Explorer > \\<pi-ip>\dashboard-photos
# Log in as user "pi" with the Samba password you set above.
# =============================================================================
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run with sudo: sudo bash deploy/setup-photos-share.sh" >&2
  exit 1
fi

KIOSK_USER="pi"
PHOTOS_DIR="/home/${KIOSK_USER}/home-dashboard/data/photos"
SHARE_NAME="dashboard-photos"
SMB_CONF="/etc/samba/smb.conf"

echo "==> Installing Samba..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y samba samba-common-bin

echo "==> Ensuring photos folder exists: ${PHOTOS_DIR}"
install -d -o "${KIOSK_USER}" -g "${KIOSK_USER}" -m 0755 "${PHOTOS_DIR}"

if grep -q "^\[${SHARE_NAME}\]" "${SMB_CONF}"; then
  echo "==> Share [${SHARE_NAME}] already present in ${SMB_CONF}; leaving it as-is."
else
  echo "==> Adding share [${SHARE_NAME}] to ${SMB_CONF}"
  cat >> "${SMB_CONF}" <<EOF

[${SHARE_NAME}]
   comment = Home dashboard ambient photos
   path = ${PHOTOS_DIR}
   browseable = yes
   read only = no
   guest ok = no
   valid users = ${KIOSK_USER}
   force user = ${KIOSK_USER}
   create mask = 0644
   directory mask = 0755
EOF
fi

echo "==> Validating config..."
testparm -s >/dev/null

echo "==> Restarting Samba..."
systemctl enable smbd >/dev/null 2>&1 || true
systemctl restart smbd

echo
echo "Done. One more step -- set the share password:"
echo "    sudo smbpasswd -a ${KIOSK_USER}"
echo
echo "Then connect from another device and drop photos into '${SHARE_NAME}'."
echo "Supported: .jpg .jpeg .png .webp .gif .bmp"

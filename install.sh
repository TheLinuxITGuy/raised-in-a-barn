#!/usr/bin/env bash
# Install:   sudo ./install.sh
# Uninstall: sudo ./install.sh --uninstall
# Works on Linux Mint and Bazzite (only writes to /etc and /usr/local).
set -euo pipefail

BIN=/usr/local/bin/idle-shutdown
CONF=/etc/idle-shutdown.conf
UNIT=/etc/systemd/system/idle-shutdown.service

[[ $EUID -eq 0 ]] || { echo "Run with sudo: sudo $0 $*" >&2; exit 1; }

if [[ ${1:-} == --uninstall ]]; then
    systemctl disable --now idle-shutdown.service 2>/dev/null || true
    rm -f "$BIN" "$CONF" "$UNIT"
    systemctl daemon-reload
    echo "Idle shutdown removed."
    exit 0
fi

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/idle-shutdown.py"

mkdir -p "$(dirname "$BIN")"
install -m 755 "$src" "$BIN"

# Keep existing settings when reinstalling.
if [[ ! -e $CONF ]]; then
    cat >"$CONF" <<'EOF'
# After editing: sudo systemctl restart idle-shutdown
IDLE_MINUTES=5
# Warning shown this many seconds before shutdown. 0 = no warning.
WARN_SECONDS=60
# yes = game controllers count as activity. no = keyboard and mouse only.
CONTROLLERS=yes
EOF
    chmod 644 "$CONF"
fi

cat >"$UNIT" <<EOF
[Unit]
Description=Power off after keyboard and mouse inactivity
After=systemd-logind.service

[Service]
ExecStart=/usr/bin/python3 $BIN
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

# Bazzite uses SELinux; make sure the new files carry the right labels.
if command -v restorecon >/dev/null; then
    restorecon -F "$(readlink -f "$BIN")" "$CONF" "$UNIT" || true
fi

systemctl daemon-reload
systemctl enable idle-shutdown.service
systemctl restart idle-shutdown.service
sleep 2
if systemctl is-active --quiet idle-shutdown.service; then
    echo "Installed and running. Watch it with: journalctl -fu idle-shutdown"
else
    echo "The service did not start:" >&2
    journalctl -u idle-shutdown -n 20 --no-pager >&2
    exit 1
fi

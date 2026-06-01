#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

sudo chown -R "$USER:$USER" /mnt/e/env/tools 2>/dev/null || true
mkdir -p /mnt/e/env/tools/vr-launchers
mkdir -p "$HOME/Desktop"
mkdir -p "$HOME/.config/autostart"

cp "$PROJECT_ROOT/scripts/launchers/"*.sh /mnt/e/env/tools/vr-launchers/
chmod +x /mnt/e/env/tools/vr-launchers/*.sh

cat > "$HOME/Desktop/VR-Auto-Start.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=VR Auto Start
Comment=Start WiVRn and WayVR for Meta Quest 3
Exec=konsole --hold -e /mnt/e/env/tools/vr-launchers/0_auto_start_vr.sh
Icon=video-display
Terminal=false
Categories=Utility;
EOF

cat > "$HOME/Desktop/Start-WiVRn.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Start WiVRn
Comment=Start WiVRn dashboard
Exec=konsole --hold -e /mnt/e/env/tools/vr-launchers/1_start_wivrn.sh
Icon=applications-games
Terminal=false
Categories=Utility;
EOF

cat > "$HOME/Desktop/Start-WayVR.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Start WayVR Screen
Comment=Start WayVR screen overlay
Exec=konsole --hold -e /mnt/e/env/tools/vr-launchers/2_start_wayvr.sh
Icon=video-display
Terminal=false
Categories=Utility;
EOF

cat > "$HOME/.config/autostart/vr-auto-start.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=VR Auto Start
Comment=Auto start WiVRn and WayVR after KDE login
Exec=/mnt/e/env/tools/vr-launchers/0_auto_start_vr.sh
Icon=video-display
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

chmod +x "$HOME/Desktop/VR-Auto-Start.desktop"
chmod +x "$HOME/Desktop/Start-WiVRn.desktop"
chmod +x "$HOME/Desktop/Start-WayVR.desktop"
chmod +x "$HOME/.config/autostart/vr-auto-start.desktop"

echo "installed VR launchers and desktop icons"

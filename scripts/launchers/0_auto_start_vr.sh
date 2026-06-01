#!/usr/bin/env bash
set -euo pipefail

LOG_DIR="$HOME/.local/state/vr-launchers"
mkdir -p "$LOG_DIR"

exec > >(tee -a "$LOG_DIR/autostart_$(date +%Y%m%d_%H%M%S).log") 2>&1

stty -ixon 2>/dev/null || true

echo "========================================"
echo " VR autostart"
echo " WiVRn → Quest接続待ち → WayVR"
echo "========================================"

flatpak kill io.github.wivrn.wivrn 2>/dev/null || true
pkill -f wivrn-dashboard 2>/dev/null || true
pkill -f wivrn-server 2>/dev/null || true
pkill -f wayvr 2>/dev/null || true
pkill -f WayVR 2>/dev/null || true
rm -rf "/run/user/$UID/wivrn" 2>/dev/null || true

/mnt/e/env/tools/vr-launchers/1_start_wivrn.sh &
WIVRN_PID="$!"

echo "WiVRn PID: $WIVRN_PID"
echo "Quest 3のWiVRn接続を待っています..."

for i in $(seq 1 600); do
  if [ -S "/run/user/$UID/wivrn/comp_ipc" ]; then
    echo "WiVRn OpenXR IPC detected."
    sleep 5
    break
  fi
  sleep 1
done

if [ ! -S "/run/user/$UID/wivrn/comp_ipc" ]; then
  echo "WARNING: 600秒待ってもWiVRn IPCが見つかりませんでした。WayVRは起動しません。"
  wait "$WIVRN_PID"
  exit 0
fi

echo "WayVRを起動します。"

/mnt/e/env/tools/vr-launchers/2_start_wayvr.sh

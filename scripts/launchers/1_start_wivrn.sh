#!/usr/bin/env bash
set -euo pipefail

stty -ixon 2>/dev/null || true

mkdir -p "$HOME/.var/app/io.github.wivrn.wivrn/config/wivrn"
mkdir -p "$HOME/.config/wivrn"

cat > "$HOME/.var/app/io.github.wivrn.wivrn/config/wivrn/config.json" <<'JSON'
{
  "scale": 1.0,
  "encoder": {
    "encoder": "nvenc",
    "codec": "h265"
  },
  "tcp-only": false
}
JSON

cp "$HOME/.var/app/io.github.wivrn.wivrn/config/wivrn/config.json" \
   "$HOME/.config/wivrn/config.json" 2>/dev/null || true

flatpak kill io.github.wivrn.wivrn 2>/dev/null || true
pkill -f wivrn-dashboard 2>/dev/null || true
pkill -f wivrn-server 2>/dev/null || true
pkill -f monado 2>/dev/null || true
pkill -f xrizer 2>/dev/null || true
rm -rf "/run/user/$UID/wivrn" 2>/dev/null || true

echo "========================================"
echo " WiVRnを NVIDIA / NVENC / H.265 で起動します"
echo " Quest 3側でWiVRnを開いてPCへ接続してください"
echo "========================================"

flatpak run io.github.wivrn.wivrn

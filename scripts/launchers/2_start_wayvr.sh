#!/usr/bin/env bash
set -euo pipefail

stty -ixon 2>/dev/null || true

APPIMAGE="$(find /mnt/e/env/tools/wayvr-appimage -maxdepth 1 -type f -iname '*.AppImage' | head -n 1)"
if [ -z "$APPIMAGE" ]; then
  echo "ERROR: WayVR AppImage が見つかりません: /mnt/e/env/tools/wayvr-appimage"
  exit 1
fi

mkdir -p "$HOME/.config/openxr/1"
mkdir -p "$HOME/.config/wayvr/conf.d"
mkdir -p "$HOME/.config/wayvr/backup"

mv "$HOME"/.config/wayvr/conf.d/*.bak* "$HOME/.config/wayvr/backup/" 2>/dev/null || true
mv "$HOME"/.config/wayvr/conf.d/*.old* "$HOME/.config/wayvr/backup/" 2>/dev/null || true

python3 - <<'PY'
import json
from pathlib import Path

base = Path("/var/lib/flatpak/app/io.github.wivrn.wivrn/x86_64/stable")
candidates = sorted(base.glob("*/files/share/openxr/1/openxr_wivrn.json"))

if not candidates:
    raise SystemExit("WiVRn の openxr_wivrn.json が見つかりません")

src = candidates[-1].resolve()
src_dir = src.parent
data = json.loads(src.read_text())
runtime = data["runtime"]

for key in ("library_path", "MND_libmonado_path"):
    value = runtime.get(key)
    if isinstance(value, str) and not value.startswith("/"):
        runtime[key] = str((src_dir / value).resolve())

out = Path.home() / ".config/openxr/1/openxr_wivrn_host.json"
active = Path.home() / ".config/openxr/1/active_runtime.json"
active_arch = Path.home() / ".config/openxr/1/active_runtime.x86_64.json"

out.write_text(json.dumps(data, indent=2, ensure_ascii=False))

for link in (active, active_arch):
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(out)

print("OpenXR runtime:", active)
PY

cat > "$HOME/.config/wayvr/conf.d/vr-desktop-tuning.yaml" <<'YAML'
use_passthrough: false
use_skybox: true

screen_render_down: false
screen_max_height: 2160

double_cursor_fix: false
pointer_lerp_factor: 1.0
focus_follows_mouse_mode: true
mouse_move_interval_ms: 5
click_freeze_time_ms: 150

space_drag_multiplier: 0.2
space_drag_unlocked: false
space_rotate_unlocked: false
sets_on_watch: false

notifications_sound_enabled: false
keyboard_sound_enabled: false
YAML

kwriteconfig6 --file kcminputrc --group Mouse --key cursorSize 32 2>/dev/null || true

echo "========================================"
echo " WayVRを起動します"
echo " 初回はKDEの画面共有許可で表示したい画面を選んでください"
echo "========================================"

rm -f /tmp/wayvr.log

cd "$(dirname "$APPIMAGE")"

XCURSOR_SIZE=32 \
XR_RUNTIME_JSON="$HOME/.config/openxr/1/active_runtime.json" \
"$APPIMAGE" --replace

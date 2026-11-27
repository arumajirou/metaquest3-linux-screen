#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
STATE="$HOME/.local/state/vr-platform-p4"
OUT="$STATE/vaapi-baseline-$(date +%Y%m%d-%H%M%S)-$$"
mkdir -p "$OUT"
exec 3>&1 4>&2
finish() {
    rc=$?
    trap - EXIT
    echo "$rc" > "$OUT/exitcode.txt"
    exec 1>&3 2>&4
    cat "$OUT/run.log"
    printf 'EXIT_CODE=%s\nOUT=%s\n' "$rc" "$OUT"
    read -r -p 'Enter to close...' </dev/tty || true
    exit "$rc"
}
trap finish EXIT
exec > "$OUT/run.log" 2>&1
trap 'echo "ERROR_LINE=$LINENO ERROR_RC=$?"' ERR
git log -1 --oneline
git status --short
[[ -z "$(git status --porcelain)" ]]
exec 9>"$STATE/native-memory.lock"
flock -n 9
[[ "$(cat /sys/class/drm/renderD129/device/vendor)" == 0x1002 ]]
/usr/bin/python3 -m py_compile scripts/p4/vaapi-baseline.py
nvidia-smi > "$OUT/nvidia-before.txt"
timeout 120 uv run --locked vr-platform doctor > "$OUT/doctor-before.json"
kscreen-doctor -j > "$OUT/displays-before.json"
LIBVA_DRIVER_NAME=radeonsi timeout 20 vainfo --display drm --device /dev/dri/renderD129 > "$OUT/vainfo.txt" 2>&1
/usr/bin/ffmpeg -version > "$OUT/ffmpeg-version.txt"
# Keep the worker alive independently of this terminal.
SESSION="vaapi-$(basename "$OUT")"
tmux new-session -d -s "$SESSION" /bin/bash -c 'umask 077; rc=0; /usr/bin/python3 "$1" "$2" > "$2/worker.log" 2>&1 || rc=$?; echo "$rc" > "$2/worker-exitcode.txt"; exit "$rc"' _ "$PWD/scripts/p4/vaapi-baseline.py" "$OUT"
echo "SESSION=$SESSION OUT=$OUT" >&3
while tmux has-session -t "$SESSION" 2>/dev/null && [[ ! -s "$OUT/worker-exitcode.txt" ]]; do
    [[ ! -f "$OUT/worker.log" ]] || tail -n 1 "$OUT/worker.log" >&3
    sleep 3
done
cat "$OUT/worker.log"
nvidia-smi > "$OUT/nvidia-after.txt"
timeout 120 uv run --locked vr-platform doctor > "$OUT/doctor-after.json"
kscreen-doctor -j > "$OUT/displays-after.json"
/usr/bin/python3 - "$OUT" <<'PY'
import json,sys
from pathlib import Path
out=Path(sys.argv[1])
for label in ("before","after"):
    d=json.loads((out/f"doctor-{label}.json").read_text())
    g=d["session"]["gpu_observation"]
    assert g["status"]=="OBSERVED" and g["nvidia_device_access_detected"] is False
    assert d["health"]["ipc_listening"] is True
    assert d["session"]["wivrn_process_seen"] and d["session"]["wayvr_process_seen"]
assert json.loads((out/"displays-before.json").read_text()) == json.loads((out/"displays-after.json").read_text())
PY
(cd "$OUT"; find . -maxdepth 1 -type f ! -name run.log ! -name SHA256SUMS ! -name exitcode.txt -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS; sha256sum -c SHA256SUMS)
[[ "$(cat "$OUT/worker-exitcode.txt")" == 0 ]]
/usr/bin/python3 - "$OUT" <<'PY'
import json, statistics, sys
from pathlib import Path
rows=json.loads((Path(sys.argv[1])/"results.json").read_text())
expected={(codec,w,h,r) for codec in ("h264_vaapi","hevc_vaapi") for w,h in ((1280,720),(1920,1080),(2560,1440),(3840,2160)) for r in (1,2,3)}
good=[x for x in rows if x["passed"]]
assert len(good)==24
assert {(x["codec"],x["width"],x["height"],x["repeat"]) for x in good}==expected
assert all(x["frames"]==300 and x["devices"]==["/dev/dri/renderD129"] for x in good)
assert not any(set(x["devices"])-{"/dev/dri/renderD129"} for x in rows)
for codec in ("h264_vaapi","hevc_vaapi"):
    for w,h in ((1280,720),(1920,1080),(2560,1440),(3840,2160)):
        group=[x for x in good if (x["codec"],x["width"],x["height"])==(codec,w,h)]
        print("MEDIAN_FPS",codec,w,h,statistics.median(x["wall_fps"] for x in group))
print("PASSED_CASES=24")
print("RETAINED_FAILED_ATTEMPTS",len(rows)-len(good))
PY
echo "STATUS=AMD_VAAPI_SYNTHETIC_VERIFIED"

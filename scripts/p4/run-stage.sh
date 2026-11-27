#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$ROOT"
[[ "$ROOT" == "$HOME/dev/vr-platform" ]]
[[ "$(git branch --show-current)" == dev/vr-platform-v1 ]]
[[ -z "$(git status --porcelain)" ]]
[[ "${XDG_SESSION_TYPE:-}" == wayland ]]
STATE="$HOME/.local/state/vr-platform-p4"
PREV="$STATE/native-adaptive-20261127-210435-805037"
RID="$(date +%Y%m%d-%H%M%S)-$$"
OUT="$STATE/native-stage-$RID"
SESSION="vr-native-stage-$RID"
mkdir -m 700 "$OUT"
exec 3>&1 4>&2
finish() {
    rc=$?
    trap - EXIT
    echo "$rc" > "$OUT/launcher-exitcode.txt"
    exec 1>&3 2>&4
    cat "$OUT/launcher.log"
    printf 'EXIT_CODE=%s\nOUT=%s\nSESSION=%s\n' "$rc" "$OUT" "$SESSION"
    read -r -p 'Enter to close...' </dev/tty || true
    exit "$rc"
}
trap finish EXIT
exec > "$OUT/launcher.log" 2>&1
exec 9>"$STATE/native-memory.lock"
flock -n 9
if tmux list-sessions -F '#{session_name}' 2>/dev/null | grep -E '^vr-native-'; then
    echo "STATUS=BLOCKED_ACTIVE_NATIVE_WORKER"
    exit 2
fi
[[ "$(cat "$PREV/worker-exitcode.txt")" == 0 ]]
(cd "$PREV"; sha256sum -c SHA256SUMS; sha256sum -c adaptive-SHA256SUMS)
SRC="$ROOT/native/screencast"
(cd "$SRC"; sha256sum -c SHA256SUMS)
bash scripts/p4/preflight-memory.sh </dev/null
for name in native.c screencast-client.h screencast-protocol.c screencast.xml controller.py pattern.py worker.sh kwin-env.py; do
    cp "$SRC/$name" "$OUT/$name"
    cmp "$SRC/$name" "$PREV/$name"
done
for name in matched-environment.json scale-rootcause.json; do
    [[ -f "$PREV/$name" && ! -L "$PREV/$name" ]]
    cp "$PREV/$name" "$OUT/$name"
done
# Reuse only the previously verified local environment; never publish it.
# A changed physical baseline blocks the run.
timeout 20 kscreen-doctor -j > "$OUT/preflight-displays.json"
/usr/bin/python3 - "$PREV" "$OUT" <<'PY'
import json, sys
from pathlib import Path
def signature(path):
    rows = [r for r in json.loads(path.read_text())["outputs"] if r.get("enabled") and r.get("connected")]
    assert len(rows) == 2 and {r["name"] for r in rows} == {"DP-1", "HDMI-A-1"}
    return {r["name"]: {k:r.get(k) for k in ("id","pos","size","scale","priority","rotation","currentModeId")} for r in rows}
prev, out = map(Path, sys.argv[1:])
assert signature(prev/"initial-displays.json") == signature(out/"preflight-displays.json")
config = json.loads((out/"matched-environment.json").read_text())
assert "KWIN_WAYLAND_NO_PERMISSION_CHECKS" not in config["environment"]
PY
cp scripts/p4/gst_stage_probe.py "$OUT/"
/usr/bin/python3 scripts/p4/prepare-stage.py "$OUT"
/usr/bin/python3 -m py_compile "$OUT/controller.py" "$OUT/gst_stage_probe.py" "$OUT/pattern.py"
bash -n "$OUT/worker.sh"
cc -std=c11 -O2 -Wall -Wextra -Werror "$OUT/native.c" "$OUT/screencast-protocol.c" $(pkg-config --cflags --libs wayland-client) -o "$OUT/vr-native-display"
nvidia-smi > "$OUT/nvidia-before.txt"
tmux new-session -d -s "$SESSION" /bin/bash "$OUT/worker.sh" "$OUT"
echo "STATUS=LAUNCHED" >&3
echo "OUT=$OUT" >&3
for ((i=0;i<240;i++)); do
    [[ ! -s "$OUT/worker-exitcode.txt" ]] || break
    if ! tmux has-session -t "$SESSION" 2>/dev/null; then sleep 2; break; fi
    [[ ! -f "$OUT/worker.log" ]] || tail -n 1 "$OUT/worker.log" >&3
    sleep 5
done
cat "$OUT/worker.log"
[[ -s "$OUT/worker-exitcode.txt" ]]
(cd "$OUT"; sha256sum -c SHA256SUMS)
cat "$OUT/final-status.txt"
nvidia-smi > "$OUT/nvidia-after.txt"
for f in "$OUT"/encode-*-final.json; do [[ ! -f "$f" ]] || cat "$f"; done
[[ "$(cat "$OUT/worker-exitcode.txt")" == 0 ]]
grep -qx 'STATUS=NATIVE_STAGE_STAGES_VERIFIED' "$OUT/final-status.txt"
echo "STATUS=P4_010H2B_FUNCTIONAL_VERIFIED"
/usr/bin/python3 - "$OUT" <<'PY'
import json,sys,statistics
from pathlib import Path
out=Path(sys.argv[1])
rows=[json.loads(p.read_text()) for p in sorted(out.glob("encode-*-final.json"))]
assert len(rows)==12
assert {(r["index"],r["route"],r["stage"]) for r in rows} == {(i,r,s) for i in (2,4) for r,s in (("cpu","raw"),("cpu","convert"),("va","convert"),("cpu","encode"),("va","encode"),("va","queue"))}
assert all(r["status"]=="VERIFIED" for r in rows)
for r in rows:
    samples=[]
    path=out/f'encode-{r["index"]}-{r["mode"]}-pattern.log'
    for line in path.read_text().splitlines():
        try:
            x=json.loads(line)
        except ValueError:
            continue
        if isinstance(x,dict) and x.get("status")=="PATTERN_SAMPLE":
            samples.append(x)
    paint_fps=timer_fps=None
    if len(samples)>=2:
        a,b=samples[0],samples[-1]
        elapsed=b["monotonic"]-a["monotonic"]
        if elapsed>0:
            paint_fps=(b["paint_callbacks"]-a["paint_callbacks"])/elapsed
            timer_fps=(b["timer_ticks"]-a["timer_ticks"])/elapsed
    print("LATENCY_SUMMARY",json.dumps(dict(index=r["index"],route=r["route"],stage=r["stage"],interval_ms=r["interval_ms"],timer_fps=timer_fps,paint_fps=paint_fps,source_fps=r["metrics"]["source"]["fps"],unique_output_fps=r["unique_output_fps"],gpu_busy_mean=r["gpu_busy_mean"],latency=r["latency"])))
PY
echo "ZERO_COPY_VERIFIED=NO"

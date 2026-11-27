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
OUT="$STATE/native-sandbox-multi-$RID"
SESSION="vr-native-sandbox-multi-$RID"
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
cp scripts/p4/{gst_sandbox_probe.py,live_policy.py,test_live_policy.py,sandbox_audit.py,test_sandbox_audit.py} "$OUT/"
(cd "$OUT"; /usr/bin/python3 -m unittest -v test_live_policy test_sandbox_audit)
/usr/bin/python3 scripts/p4/prepare-sandbox-multi.py "$OUT"
/usr/bin/python3 -m py_compile "$OUT/controller.py" "$OUT/gst_sandbox_probe.py" "$OUT/pattern.py"
uv run --locked ruff check --select F821,F822,F823 "$OUT/controller.py" "$OUT/pattern.py" "$OUT/gst_sandbox_probe.py"
command -v bwrap
command -v strace
bash -n "$OUT/worker.sh"
cc -std=c11 -O2 -Wall -Wextra -Werror "$OUT/native.c" "$OUT/screencast-protocol.c" $(pkg-config --cflags --libs wayland-client) -o "$OUT/vr-native-display"
nvidia-smi > "$OUT/nvidia-before.txt"
tmux new-session -d -s "$SESSION" /bin/bash "$OUT/worker.sh" "$OUT"
echo "STATUS=LAUNCHED" >&3
echo "OUT=$OUT" >&3
for ((i=0;i<240;i++)); do
    [[ ! -s "$OUT/worker-exitcode.txt" ]] || break
    if ! tmux has-session -t "$SESSION" 2>/dev/null; then sleep 2; break; fi
    [[ ! -f "$OUT/worker.log" ]] || tail -n 1 "$OUT/worker.log" | cut -c1-300 >&3
    sleep 5
done
cat "$OUT/worker.log"
[[ -s "$OUT/worker-exitcode.txt" ]]
(cd "$OUT"; sha256sum -c SHA256SUMS)
cat "$OUT/final-status.txt"
nvidia-smi > "$OUT/nvidia-after.txt"
WORKER_RC="$(cat "$OUT/worker-exitcode.txt")"
if [[ "$WORKER_RC" != 0 ]]; then
    for f in "$OUT"/live-*-pattern.log "$OUT"/live-*-probe.log; do
        [[ ! -f "$f" ]] || { echo "=== $f ==="; tail -n 20 "$f"; }
    done
    exit "$WORKER_RC"
fi
cat "$OUT/live-selection.json" "$OUT/live-transitions.json"
grep -qx 'STATUS=NATIVE_SANDBOX_MULTI_STAGES_VERIFIED' "$OUT/final-status.txt"
echo "STATUS=P4_010H5D03_EXPERIMENT_VERIFIED"
/usr/bin/python3 - "$OUT" <<'PY'
import json,sys,statistics
from pathlib import Path
out=Path(sys.argv[1])
selection=json.loads((out/"live-selection.json").read_text())
assert selection["functional_pass"] and selection["foreground_switches_verified"]
assert selection["production_changed"] is False
assert len(selection["sandbox_audits"])==6 and all(a["passed"] for a in selection["sandbox_audits"])
print("LIVE_SELECTION",json.dumps(selection))
PY
echo "ZERO_COPY_VERIFIED=NO"

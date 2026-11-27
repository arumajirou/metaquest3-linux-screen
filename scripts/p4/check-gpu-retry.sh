#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
OUT="$HOME/.local/state/vr-platform-p4/gpu-retry-check-$(date +%Y%m%d-%H%M%S)-$$"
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
git log -1 --oneline
trap 'echo "ERROR_LINE=$LINENO ERROR_RC=$?"' ERR
git status --short
if [[ -n "$(git status --porcelain)" ]]; then
    echo "STATUS=BLOCKED_DIRTY_WORKTREE"
    exit 2
fi
echo "GIT_CLEAN=PASS"
uv run --locked ruff check src/vr_platform/diagnostics.py tests/unit/test_gpu_retry.py
uv run --locked pytest -q tests/unit/test_gpu_retry.py tests/unit/test_gpu_observation_security.py
for i in 1 2 3; do
    timeout 120 uv run --locked vr-platform doctor > "$OUT/doctor-$i.json"
done
/usr/bin/python3 - "$OUT" <<'PY'
import json, sys
from pathlib import Path
paths = sorted(Path(sys.argv[1]).glob("doctor-*.json"))
assert len(paths) == 3
for path in paths:
    d = json.loads(path.read_text())
    g = d["session"]["gpu_observation"]
    print(path.name, json.dumps(g))
    assert d["health"]["ipc_listening"] is True
    assert d["session"]["wivrn_process_seen"] is True
    assert d["session"]["wayvr_process_seen"] is True
    assert g["status"] == "OBSERVED"
    assert g["nvidia_device_access_detected"] is False
    assert all(a["nvidia_device_access_detected"] is not True for a in g["observation_attempts"])
    assert g["permission_errors"] == g["other_errors"] == g["unknown_vendor_count"] == 0
PY
nvidia-smi > "$OUT/nvidia.txt"
cat "$OUT/nvidia.txt"
(cd "$OUT"; sha256sum doctor-*.json nvidia.txt > SHA256SUMS; sha256sum -c SHA256SUMS)
echo "STATUS=GPU_RETRY_CHECK_VERIFIED"

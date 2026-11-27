#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

OUT="$1"
RID="$(basename "$OUT")"

cd "$HOME/dev/vr-platform"

BIN="$OUT/vr-native-display"
APPDIR="$HOME/.local/share/applications"
DESKTOP="$APPDIR/org.local.vrplatform.$RID.desktop"

CREATED=0

exec > "$OUT/worker.log" 2>&1

cache_env() {
    timeout 30 /usr/bin/python3 \
        "$OUT/kwin-env.py" "$@"
}

finish() {
    RC=$?
    trap - EXIT
    set +e

    if [[ "$CREATED" == "1" ]]; then
        rm -f -- "$DESKTOP"

        cache_env /usr/bin/kbuildsycoca6 \
            --noincremental \
            > "$OUT/cache-cleanup.log" 2>&1

        CLEAN_RC=$?

        if (( CLEAN_RC != 0 )); then
            RC=1
        fi

        REVOKED=0

        for ATTEMPT in 1 2 3 4 5; do
            timeout 10 "$BIN" --check \
                > "$OUT/revoke-$ATTEMPT.txt" 2>&1

            if grep -qx 'AUTHORIZATION=NO VERSION=0' \
                "$OUT/revoke-$ATTEMPT.txt"
            then
                REVOKED=1
                break
            fi

            sleep 2
        done

        echo "AUTHORIZATION_REMOVAL_VERIFIED=$REVOKED"

        if [[ "$REVOKED" != "1" ]]; then
            RC=1
        fi
    fi

    timeout 20 kscreen-doctor -j \
        > "$OUT/final-displays.json"

    if [[ "$?" != "0" ]]; then
        RC=1
    else
        /usr/bin/python3 - "$OUT" <<'PY'
import json
import sys
from pathlib import Path

out = Path(sys.argv[1])

def state(name):
    rows = json.loads(
        (out / name).read_text()
    )["outputs"]

    active = [
        r for r in rows
        if r.get("connected") and r.get("enabled")
    ]

    assert len(active) == 2

    assert {r["name"] for r in active} == {
        "DP-1", "HDMI-A-1"
    }

    return {
        r["name"]: {
            k: r.get(k)
            for k in (
                "id", "uuid", "pos",
                "scale", "priority", "rotation",
                "currentModeId", "size",
            )
        }
        for r in active
    }

assert state("initial-displays.json") == state(
    "final-displays.json"
)

print("FINAL_PHYSICAL_RESTORE=PASS")
PY

        if [[ "$?" != "0" ]]; then
            RC=1
        fi
    fi

    if [[ -e "$DESKTOP" || -L "$DESKTOP" ]]; then
        echo "TEMP_DESKTOP_REMOVED=FAIL"
        RC=1
    else
        echo "TEMP_DESKTOP_REMOVED=PASS"
    fi

    ps -eo pid,ppid,comm \
        | grep -Ei 'wivrn|wayvr|AppRun' \
        > "$OUT/vr-after.txt" || true

    if diff -u \
        "$OUT/vr-before.txt" \
        "$OUT/vr-after.txt"
    then
        echo "VR_PROCESSES_UNCHANGED=PASS"
    else
        RC=1
    fi

    timeout 120 uv run --locked vr-platform doctor \
        > "$OUT/doctor.json"

    if [[ "$?" != "0" ]]; then
        RC=1
    else
        /usr/bin/python3 - "$OUT/doctor.json" <<'PY'
import json
import sys

with open(sys.argv[1]) as f:
    d = json.load(f)

assert d["health"]["ipc_listening"] is True
assert d["session"]["wivrn_process_seen"] is True
assert d["session"]["wayvr_process_seen"] is True

gpu = d["session"]["gpu_observation"]

assert gpu["status"] == "OBSERVED"
assert gpu["process_count"] > 0
assert gpu["permission_errors"] == 0
assert gpu["other_errors"] == 0
assert gpu["unknown_vendor_count"] == 0
assert gpu["nvidia_device_access_detected"] is False

print(json.dumps(gpu, indent=2))
print("VR_PROCESS_IPC_GPU_CHECK=PASS")
PY

        if [[ "$?" != "0" ]]; then
            RC=1
        fi
    fi

    if [[ -n "$(git status --porcelain)" ]]; then
        RC=1
    fi

    if [[ "$RC" == "0" ]]; then
        echo "STATUS=NATIVE_ADAPTIVE_STAGES_VERIFIED" \
            > "$OUT/final-status.txt"
    else
        echo "STATUS=NATIVE_ADAPTIVE_REVIEW_REQUIRED" \
            > "$OUT/final-status.txt"
    fi

    (
        cd "$OUT"

        find . -maxdepth 1 -type f \
            ! -name SHA256SUMS \
            ! -name worker.log \
            ! -name launcher.log \
            ! -name '*exitcode.txt' \
            -print0 \
        | sort -z \
        | xargs -0 sha256sum > SHA256SUMS

        sha256sum -c SHA256SUMS
    )

    if [[ "$?" != "0" ]]; then
        RC=1
        echo "STATUS=ARTIFACT_INTEGRITY_FAILED" \
            > "$OUT/final-status.txt"
    fi

    echo "$RC" > "$OUT/worker-exitcode.txt"

    echo "WORKER_EXIT_CODE=$RC"
    cat "$OUT/final-status.txt"

    exit "$RC"
}

trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'echo "ERROR_LINE=$LINENO RC=$?"' ERR

echo "=== A. BASELINE ==="

date -Is

timeout 20 kscreen-doctor -j \
    > "$OUT/initial-displays.json"

ps -eo pid,ppid,comm \
    | grep -Ei 'wivrn|wayvr|AppRun' \
    > "$OUT/vr-before.txt" || true

timeout 10 "$BIN" --check \
    > "$OUT/auth-before.txt" 2>&1

cat "$OUT/auth-before.txt"

grep -qx 'AUTHORIZATION=NO VERSION=0' \
    "$OUT/auth-before.txt"

echo "=== B. REGISTER DEDICATED NATIVE CLIENT ==="

mkdir -p "$APPDIR"

[[ ! -e "$DESKTOP" && ! -L "$DESKTOP" ]]

(
    set -o noclobber

    cat > "$DESKTOP" <<DESKTOP
[Desktop Entry]
Type=Application
Name=VR Platform Native Display Test
Exec=$BIN --check
TryExec=$BIN
Terminal=false
NoDisplay=true
Categories=Utility;
X-KDE-Wayland-Interfaces=zkde_screencast_unstable_v1
DESKTOP
)

CREATED=1
chmod 644 "$DESKTOP"

cp "$DESKTOP" "$OUT/native-probe.desktop"

cache_env /usr/bin/kbuildsycoca6 \
    --noincremental \
    > "$OUT/cache-refresh.log" 2>&1

echo "=== C. VERIFY AUTHORIZATION ==="

GRANTED=0

for ATTEMPT in 1 2 3 4 5; do
    timeout 10 "$BIN" --check \
        > "$OUT/auth-$ATTEMPT.txt" 2>&1

    cat "$OUT/auth-$ATTEMPT.txt"

    if grep -Eq '^AUTHORIZATION=YES VERSION=[2-5]$' \
        "$OUT/auth-$ATTEMPT.txt"
    then
        GRANTED=1
        break
    fi

    sleep 2
done

[[ "$GRANTED" == "1" ]]

echo "NATIVE_CLIENT_AUTHORIZATION=PASS"

echo "=== D. STAGED DISPLAY TEST ==="

timeout -k 30 900 \
    /usr/bin/python3 -u "$OUT/controller.py"

echo "ALL_DYNAMIC_STAGES=PASS"


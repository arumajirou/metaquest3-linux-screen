#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STATE="$HOME/.local/state/vr-platform-p4"
SRC="$STATE/wayvr-source-audit-20261127-234224-1301016/wayvr"
REPAIR="$STATE/wayvr-shader-repair-v4-20261128-001818-1419375"
OLD="$STATE/p4-011b-05b-20261128-004048-1503189/wayvr"
EXPECTED=a4134030fe30e659773049f3cafe71179f562a6a
RID="$(date +%Y%m%d-%H%M%S)-$$"
OUT="$STATE/p4-06h-admission-$RID"
WORK="$OUT/wayvr"
mkdir -p "$OUT"
exec 3>&1 4>&2
finish() {
  rc=$?; trap - EXIT; set +e
  printf '%s\n' "$rc" > "$OUT/exitcode.txt"
  exec 1>&3 2>&4
  (cd "$OUT"; find . -maxdepth 1 -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 -r sha256sum > SHA256SUMS; sha256sum -c SHA256SUMS)
  tail -n 80 "$OUT/run.log"
  echo "EXIT_CODE=$rc OUT=$OUT"
  exit "$rc"
}
trap finish EXIT
exec > "$OUT/run.log" 2>&1
echo "RUN_ID=$RID"
git -C "$HERE" rev-parse HEAD > "$OUT/manager-commit.txt"
exec 9> "$STATE/p4-011b-05b-contract.lock"
flock -n 9 || { echo "BLOCKED: previous registry worker active"; exit 75; }
[[ "$(git -C "$SRC" rev-parse HEAD)" == "$EXPECTED" ]]
[[ -z "$(git -C "$SRC" status --porcelain)" ]]
(cd "$REPAIR"; sha256sum -c binary-SHA256SUMS)
if [[ -d "$OLD" ]]; then
  git -C "$OLD" status --short > "$OUT/previous-status.txt"
fi
git -C "$SRC" worktree add -b "dev/p4-06h-admission-$RID" "$WORK" "$EXPECTED"
cd "$WORK"
sha256sum Cargo.lock > "$OUT/cargo-lock.sha256"
cp "$HERE/dynamic_screen.rs" wayvr-ipc/src/dynamic_screen.rs
printf '\n pub mod dynamic_screen;\n' >> wayvr-ipc/src/lib.rs
rustfmt --edition 2024 wayvr-ipc/src/dynamic_screen.rs
sed -i 's/^ pub mod dynamic_screen;/pub mod dynamic_screen;/' wayvr-ipc/src/lib.rs
cp "$HERE/transport.rs" wayvr-ipc/src/dynamic_transport.rs
printf '\npub mod dynamic_transport;\n' >> wayvr-ipc/src/lib.rs
rustfmt --edition 2024 wayvr-ipc/src/dynamic_transport.rs
[[ "$(uname -s)" == Linux && "$(uname -m)" == x86_64 ]]
cp "$HERE/peer.rs" wayvr-ipc/src/dynamic_peer.rs
printf '\n#[cfg(all(target_os = "linux", target_arch = "x86_64"))]\npub mod dynamic_peer;\n' >> wayvr-ipc/src/lib.rs
rustfmt --edition 2024 wayvr-ipc/src/dynamic_peer.rs
python3 "$HERE/apply-overlay.py"
python3 "$HERE/apply-capture.py"
cp "$HERE/dynamic-capture.rs" wayvr/src/overlays/screen/dynamic.rs
rustfmt --edition 2024 wayvr/src/overlays/screen/dynamic.rs
cp "$HERE/lifecycle.rs" wayvr/src/overlays/screen/dynamic_lifecycle.rs
printf '\n#[cfg(feature = "pipewire")]\npub(crate) mod dynamic_lifecycle;\n' >> wayvr/src/overlays/screen/mod.rs
# Lifecycle is a sibling module; import the capture bridge from dynamic.
sed -i 's/use super::{PendingCapture, Readiness, SourceResolver, register};/use super::dynamic::{PendingCapture, Readiness, SourceResolver, register};/' wayvr/src/overlays/screen/dynamic_lifecycle.rs
rustfmt --edition 2024 wayvr/src/overlays/screen/dynamic_lifecycle.rs
python3 "$HERE/apply-mainloop.py"
python3 "$HERE/apply-portal.py"
python3 "$HERE/apply-serial.py"
python3 "$HERE/apply-revoke.py"
python3 "$HERE/apply-portal-bridge.py"
python3 "$HERE/apply-portal-owned.py"
python3 "$HERE/apply-portal-async-close.py"
python3 "$HERE/apply-portal-watch.py"
python3 "$HERE/apply-active-watch.py"
python3 "$HERE/apply-portal-admission.py"
rustfmt --edition 2024 wayvr/src/overlays/screen/dynamic.rs wayvr/src/overlays/screen/dynamic_lifecycle.rs
mkdir -p wlx-capture/tests
cp "$HERE/portal-owned-smoke.rs" wlx-capture/tests/portal_virtual_smoke.rs
CACHE="$STATE/p4-06-bridge-20261128-005157-1539394"
[[ "$(cat "$CACHE/exitcode.txt")" == 0 ]]
(cd "$CACHE"; sha256sum -c SHA256SUMS)
[[ -d "$CACHE/target/plain" ]]
export CARGO_TARGET_DIR="$CACHE/target"
echo "CACHE=$CARGO_TARGET_DIR"
export CMAKE="$REPAIR/cmake-compat.sh"
export CMAKE_POLICY_VERSION_MINIMUM=3.5
export CXXFLAGS="-include cstdint"
[[ -x "$CMAKE" ]] || { echo "BLOCKED: successful CMake wrapper not executable"; exit 75; }
bash -n "$CMAKE"
export CARGO_BUILD_JOBS=8
export CUDA_VISIBLE_DEVICES=""
# Prior IPC tests already passed; this gate checks modified WayVR itself.
timeout 3600 cargo check --locked --offline -j 8 --profile plain -p wayvr --no-default-features --features openxr,wayland,vulkano-shaders/shaderc-build-from-source
timeout 1800 cargo test --locked --offline -j 8 --profile plain -p wayvr --no-default-features --features openxr,wayland,vulkano-shaders/shaderc-build-from-source -- --nocapture
timeout 600 cargo test --locked --offline -j 8 --profile plain -p wlx-capture --features pipewire --test portal_virtual_smoke --no-run
if [[ "${PORTAL_WATCH_SMOKE:-0}" == 1 ]]; then
  timeout --kill-after=10s 120s cargo test --locked --offline -j 8 --profile plain -p wayvr --no-default-features --features openxr,wayland,vulkano-shaders/shaderc-build-from-source portal_live_tests::active_capture_close -- --ignored --nocapture --test-threads=1
  grep -q 'ACTIVE_FRAME_SAMPLES=3' "$OUT/run.log"
  grep -q 'ACTIVE_CLOSE_WORKER_EXIT=PASS' "$OUT/run.log"
  grep -q 'STATUS=ACTIVE_CAPTURE_CLOSE_PASS' "$OUT/run.log"
fi
if [[ "${PORTAL_SMOKE:-0}" == 1 ]]; then
  echo "INTERACTIVE_SELECTION=ENABLED"
  timeout --kill-after=10s 120s cargo test --locked --offline -j 8 --profile plain -p wlx-capture --features pipewire --test portal_virtual_smoke -- --ignored --nocapture --test-threads=1
else
  echo "PORTAL_RUNTIME=NOT_RUN"
fi
if [[ "${PORTAL_SMOKE:-0}" == 1 ]]; then
  grep -q '^PORTAL_SOURCE_SERIAL=OBSERVED ' "$OUT/run.log"
  grep -q 'WORKER_EXIT_AFTER_REVOKE=PASS' "$OUT/run.log"
  grep -q 'STATUS=PORTAL_REVOKE_SMOKE_PASS' "$OUT/run.log"
  grep -q '^PORTAL_EXPECTED_SERIAL=REJECTED' "$OUT/run.log"
  grep -q 'STATUS=PORTAL_NEGATIVE_SMOKE_PASS' "$OUT/run.log"
fi
for test in close_permit_limits_and_releases confirmed_closed_no_worker close_negative_result_latches shutdown_blocks_admission cleanup_fault_blocks_admission; do
  grep -Fq "$test ... ok" "$OUT/run.log"
done
timeout 1800 cargo build --locked --offline -j 8 --profile plain -p wayvr --no-default-features --features openxr,wayland,vulkano-shaders/shaderc-build-from-source
install -m 0700 "$CARGO_TARGET_DIR/plain/wayvr" "$OUT/wayvr-isolated"
test -s "$OUT/wayvr-isolated"
echo "ISOLATED_BINARY_BUILT=PASS"
echo "ISOLATED_BINARY_RUNTIME=NOT_RUN"
sha256sum -c "$OUT/cargo-lock.sha256"
(cd "$REPAIR"; sha256sum -c binary-SHA256SUMS)
git diff --check
git status --short > "$OUT/status.txt"
git diff > "$OUT/tracked.patch"
git diff --no-index /dev/null wayvr-ipc/src/dynamic_screen.rs > "$OUT/registry.patch" || [[ $? == 1 ]]
git diff --no-index /dev/null wayvr-ipc/src/dynamic_transport.rs > "$OUT/transport.patch" || [[ $? == 1 ]]
git diff --no-index /dev/null wayvr-ipc/src/dynamic_peer.rs > "$OUT/peer.patch" || [[ $? == 1 ]]
git diff --no-index /dev/null wayvr/src/overlays/screen/dynamic.rs > "$OUT/capture.patch" || [[ $? == 1 ]]
git diff --no-index /dev/null wayvr/src/overlays/screen/dynamic_lifecycle.rs > "$OUT/lifecycle.patch" || [[ $? == 1 ]]
git diff --no-index /dev/null wlx-capture/tests/portal_virtual_smoke.rs > "$OUT/smoke.patch" || [[ $? == 1 ]]
echo 'STATUS=PORTAL_ADMISSION_BUILD_GATE_PASS'

#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
OUT="${XDG_STATE_HOME:-$HOME/.local/state}/vr-platform-p4/memory-preflight-$(date +%Y%m%d-%H%M%S)-$$"
mkdir -p "$OUT"
exec 3>&1 4>&2
finish() {
    rc=$?
    trap - EXIT
    printf '%s\n' "$rc" > "$OUT/exitcode.txt"
    exec 1>&3 2>&4
    cat "$OUT/run.log"
    printf 'EXIT_CODE=%s\nOUT=%s\n' "$rc" "$OUT"
    if [[ -t 0 ]]; then read -r -p 'Enter to close...' || true; fi
    exit "$rc"
}
trap finish EXIT
exec > "$OUT/run.log" 2>&1
git log -1 --oneline
/usr/bin/python3 - <<'PY'
import importlib
import json

result = {}
for name in ("Gst", "GstAllocators"):
    try:
        import gi
        gi.require_version(name, "1.0")
        module = importlib.import_module("gi.repository." + name)
        result[name] = True
        if name == "GstAllocators":
            result["allocator_api"] = all(
                hasattr(module, api)
                for api in ("is_dmabuf_memory", "is_fd_memory")
            )
    except (ImportError, ValueError) as exc:
        result[name] = False
        result[name + "_error"] = str(exc)
print(json.dumps(result, indent=2))
if not all(result.get(key) for key in ("Gst", "GstAllocators", "allocator_api")):
    print("STATUS=BLOCKED_GI_CAPABILITY")
    raise SystemExit(2)
print("STATUS=GI_CAPABILITY_VERIFIED")
PY

"""Separate traced HEVC audits from untraced performance measurements."""
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

from vaapi_trace import inspect_trace

out = Path(sys.argv[1])
dev = Path("/dev/dri/renderD129")
pci = (Path("/sys/class/drm") / dev.name / "device").resolve(strict=True)
assert dev.is_char_device()
assert pci.name == "0000:71:00.0"
assert (pci / "vendor").read_text().strip() == "0x1002"
assert (pci / "driver").resolve().name == "amdgpu"
assert (os.major(dev.stat().st_rdev), os.minor(dev.stat().st_rdev)) == (226, 129)
env = os.environ | {"LIBVA_DRIVER_NAME": "radeonsi"}
sizes = ("1280x720", "1920x1080", "2560x1440", "3840x2160")
rows = []
for size in sizes:
    for mode, repeat in (("audit", 1), ("speed", 1), ("speed", 2), ("speed", 3), ("audit", 2)):
        label = f"hevc-{size}-{mode}-{repeat}"
        progress = out / f"{label}.progress"
        trace = out / f"{label}.strace"
        command = [
            "/usr/bin/ffmpeg", "-hide_banner", "-nostdin", "-vaapi_device", str(dev),
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=60",
            "-an", "-vf", "format=nv12,hwupload", "-c:v", "hevc_vaapi",
            "-b:v", "12M", "-g", "60", "-bf", "0", "-frames:v", "300",
            "-progress", str(progress), "-nostats", "-f", "null", "-"
        ]
        if mode == "audit":
            command = ["/usr/bin/strace", "-f", "-qq", "-yy",
                       "-e", "trace=open,openat,openat2,close",
                       "-o", str(trace), *command]
        start = time.monotonic()
        busy = []
        errors = []
        with (out / f"{label}.log").open("w") as log:
            proc = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True)
            try:
                while proc.poll() is None:
                    if time.monotonic() - start > 120:
                        errors.append("timeout")
                        break
                    try:
                        busy.append(int((pci / "gpu_busy_percent").read_text()))
                    except (OSError, ValueError):
                        pass
                    time.sleep(0.05)
            finally:
                if proc.poll() is None:
                    import signal
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait(timeout=5)
        elapsed = time.monotonic() - start
        p = progress.read_text() if progress.exists() else ""
        frames = re.findall(r"^frame=\s*(\d+)", p, re.M)
        count = int(frames[-1]) if frames else 0
        audit = inspect_trace(trace.read_text()) if mode == "audit" and trace.exists() else None
        passed = proc.returncode == 0 and count == 300 and "progress=end" in p and not errors
        if mode == "audit":
            passed = passed and audit is not None and audit["passed"]
        row = dict(size=size, mode=mode, repeat=repeat, frames=count,
                   wall_seconds=elapsed, wall_fps=count/elapsed if mode == "speed" else None,
                   gpu_busy_mean=statistics.mean(busy) if busy else None,
                   audit=audit, errors=errors, returncode=proc.returncode, passed=passed,
                   device_observation="STRACE" if mode == "audit" else "NOT_TRACED")
        rows.append(row)
        (out / "results.json").write_text(json.dumps(rows, indent=2))
        print(json.dumps(row), flush=True)
        if not passed:
            sys.exit(1)
assert len(rows) == 20 and all(r["passed"] for r in rows)
for size in sizes:
    print("HEVC_MEDIAN_FPS", size, statistics.median(
        r["wall_fps"] for r in rows if r["size"] == size and r["mode"] == "speed"))
print("HEVC_AUDITS=8/8 SPEED_CASES=12/12")

"""Synthetic AMD VAAPI baseline; no desktop capture or output video."""
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

out = Path(sys.argv[1])
device = Path("/dev/dri/renderD129")
assert device.is_char_device()
pci = (Path("/sys/class/drm") / device.name / "device").resolve(strict=True)
assert pci.name == "0000:71:00.0"
assert (pci / "vendor").read_text().strip() == "0x1002"
assert (pci / "driver").resolve().name == "amdgpu"
env = os.environ | {"LIBVA_DRIVER_NAME": "radeonsi"}
results = []
for codec in ("h264_vaapi", "hevc_vaapi"):
    for width, height in ((1280,720),(1920,1080),(2560,1440),(3840,2160)):
        for repeat in (1,2,3):
            for attempt in (1, 2):
                label = f"{codec}-{width}x{height}-r{repeat}-a{attempt}"
                command = [
                    "/usr/bin/ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "info",
                    "-vaapi_device", str(device), "-f", "lavfi", "-i",
                    f"testsrc2=size={width}x{height}:rate=60",
                    "-an", "-vf", "format=nv12,hwupload", "-c:v", codec,
                    "-b:v", "12M", "-g", "60", "-bf", "0", "-frames:v", "300",
                    "-progress", str(out / f"{label}.progress"), "-nostats", "-f", "null", "-"
                ]
                seen = set()
                errors = []
                observation_errors = []
                busy = []
                started = time.monotonic()
                with (out / f"{label}.log").open("w") as log:
                    proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
                    try:
                        while proc.poll() is None:
                            if time.monotonic() - started > 90:
                                errors.append("timeout")
                                break
                            try:
                                for fd in Path(f"/proc/{proc.pid}/fd").iterdir():
                                    try:
                                        target = str(fd.readlink())
                                    except FileNotFoundError:
                                        continue
                                    if target.startswith("/dev/dri/") or target.startswith("/dev/nvidia"):
                                        seen.add(target)
                                        if target != str(device):
                                            errors.append("unexpected GPU device: " + target)
                            except FileNotFoundError as exc:
                                observation_errors.append({"type": type(exc).__name__, "errno": exc.errno, "stage": "fd_scan", "process_returncode": proc.poll()})
                                if proc.returncode is None:
                                    errors.append("fd_scan_missing_while_running")
                            except OSError as exc:
                                observation_errors.append({"type": type(exc).__name__, "errno": exc.errno, "stage": "fd_scan_or_readlink", "process_returncode": proc.poll()})
                                errors.append(type(exc).__name__)
                            try:
                                busy.append(int((pci / "gpu_busy_percent").read_text()))
                            except (OSError, ValueError):
                                pass
                            if errors:
                                break
                            time.sleep(0.05)
                    finally:
                        if proc.poll() is None:
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                                proc.wait(timeout=5)
                elapsed = time.monotonic() - started
                progress = out / f"{label}.progress"
                text = progress.read_text() if progress.exists() else ""
                frames = [int(v) for v in re.findall(r"^frame=\s*(\d+)", text, re.M)]
                frame_count = frames[-1] if frames else 0
                passed = proc.returncode == 0 and frame_count == 300 and "progress=end" in text and str(device) in seen and not errors
                row = dict(codec=codec,width=width,height=height,repeat=repeat,frames=frame_count,
                           wall_seconds=elapsed,wall_fps=frame_count/elapsed,devices=sorted(seen),
                           gpu_busy_mean=statistics.mean(busy) if busy else None,
                           returncode=proc.returncode,errors=errors,observation_errors=observation_errors,
                           attempt=attempt,passed=passed)
                results.append(row)
                (out / "results.json").write_text(json.dumps(results,indent=2))
                print(json.dumps(row),flush=True)
                if passed:
                    break
                # Retain the failed attempt; retry only a completed encode with an
                # isolated permission observation failure. Never retry GPU violations.
                if not (proc.returncode == 0 and frame_count == 300 and "progress=end" in text
                        and str(device) in seen and errors == ["PermissionError"] and attempt < 2):
                    sys.exit(1)
                print("RETRY_INCOMPLETE_OBSERVATION", label, flush=True)
print("SYNTHETIC_VAAPI_BASELINE=PASS")

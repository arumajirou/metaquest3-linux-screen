"""Create a run-local derivative; never modify the imported baseline."""
import ast
import sys
from pathlib import Path

out = Path(sys.argv[1])
source = out / "controller.py"
text = source.read_text()
marker = "def interrupted(sig, frame):"
assert text.count(marker) == 1
helper = '''
def memory_capture(index, mode):
    verify_live(f"memory-{index}-{mode}-before")
    client = clients[index]
    assert pipewire_serial(client["node"], pipewire_objects()) == client["serial"]
    label = f"memory-{index}-{mode}"
    result_path = out / f"{label}-result.json"
    pattern_log = out / f"{label}-pattern.log"
    probe = None
    with pattern_log.open("w") as fp:
        pattern = subprocess.Popen(
            ["/usr/bin/python3", str(out / "pattern.py"), client["name"]],
            stdout=fp, stderr=subprocess.STDOUT,
            env=os.environ | {"QT_QPA_PLATFORM": "wayland",
                              "QT_QUICK_BACKEND": "software",
                              "VRP_DAMAGE_MODE": "small", "VRP_INTERVAL_MS": "33"})
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if pattern.poll() is not None:
                    raise RuntimeError("pattern exited")
                if '"status": "PATTERN_READY"' in pattern_log.read_text():
                    break
                time.sleep(0.2)
            else:
                raise TimeoutError("pattern readiness")
            with (out / f"{label}-probe.log").open("w") as log:
                probe = subprocess.Popen(
                    ["/usr/bin/python3", str(out / "gst_memory_probe.py"),
                     client["serial"], str(client["size"]["width"]),
                     str(client["size"]["height"]), mode, str(result_path)],
                    stdout=log, stderr=subprocess.STDOUT)
                try:
                    rc = probe.wait(timeout=40)
                except subprocess.TimeoutExpired:
                    stop_process(probe)
                    rc = 124
            if result_path.exists():
                report = json.loads(result_path.read_text())
            else:
                report = {"status": "FAILED", "errors": ["missing probe result"]}
            if rc != 0 or pattern.poll() is not None:
                report["status"] = "PARTIALLY_VERIFIED"
            report.update(index=index, mode=mode, returncode=rc)
        finally:
            if probe is not None:
                stop_process(probe)
            stop_process(pattern)
    verify_live(f"memory-{index}-{mode}-after")
    (out / f"{label}-final.json").write_text(json.dumps(report, indent=2))
    print("MEMORY_RESULT", json.dumps(report), flush=True)
    return report


'''
text = text.replace(marker, helper + marker)
start = text.index("    configurations = [")
end = text.index("\nfinally:", start)
text = text[:start] + '''    for index in range(1, 7):
        capture_results.append(memory_capture(index, "default"))
    capture_pass = all(r["status"] == "VERIFIED" for r in capture_results)
    if capture_pass:
        for index in (2, 4):
            capture_results.append(memory_capture(index, "dmabuf"))
    print("DIRECT_BUFFER_CAPTURE=" + ("PASS" if capture_pass else "PARTIAL"), flush=True)
''' + text[end:]
ast.parse(text)
source.write_text(text)
worker = out / "worker.sh"
text = worker.read_text()
for old, new in (
    ("NATIVE_ADAPTIVE_STAGES_VERIFIED", "NATIVE_MEMORY_STAGES_VERIFIED"),
    ("NATIVE_ADAPTIVE_REVIEW_REQUIRED", "NATIVE_MEMORY_REVIEW_REQUIRED"),
):
    assert text.count(old) == 1
    text = text.replace(old, new)
worker.write_text(text)

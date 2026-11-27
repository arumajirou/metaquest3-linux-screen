"""Parse successful character-device returns from strace -yy."""
import re

CHAR = re.compile(r"=\s*\d+<(/dev/[^<>]+)<char\s+(\d+):(\d+)>>")
GPU_PATH = re.compile(r"/dev/(?:dri/|nvidia)")


def inspect_trace(trace):
    devices = sorted({
        (path, int(major), int(minor))
        for path, major, minor in CHAR.findall(trace)
    })
    gpu = [d for d in devices if GPU_PATH.match(d[0]) or d[1] == 226]
    # Reject unparsed successful GPU-path returns, except directory enumeration.
    unparsed = [
        line for line in trace.splitlines()
        if re.search(r"=\s*\d+</dev/(?:dri/|nvidia)", line)
        and not CHAR.search(line)
    ]
    return {
        "devices": devices,
        "gpu_devices": gpu,
        "unparsed": unparsed,
        "passed": gpu == [("/dev/dri/renderD129", 226, 129)] and not unparsed,
    }

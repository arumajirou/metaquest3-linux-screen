"""Encode only the owned virtual display, discard encoded payload."""
import json
import os
import sys
import time
from pathlib import Path

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

serial, width, height, mode, destination = sys.argv[1:]
codec, route, rate, repeat = mode.split('-')
assert route in ('cpu', 'va') and rate in ('8000', '12000') and repeat in ('1', '2')
bitrate = int(rate)
assert serial.isdecimal() and int(serial) > 0
assert codec in ("h264", "h265")
expected = (int(width), int(height))
device = "/dev/dri/renderD129"
assert Path("/sys/class/drm/renderD129/device/vendor").read_text().strip() == "0x1002"
os.environ["LIBVA_DRIVER_NAME"] = "radeonsi"
Gst.init(None)
factory = None
for name in (f"varenderD129{codec}enc", f"va{codec}enc"):
    candidate = Gst.ElementFactory.make(name)
    if candidate is not None and candidate.find_property("device-path"):
        if candidate.get_property("device-path") == device:
            factory = name
            break
if factory is None:
    raise RuntimeError("No VA encoder with verified AMD device-path")
conversion = "videoconvert ! video/x-raw,format=NV12"
if route == "va":
    post = None
    for name in ("varenderD129postproc", "vapostproc"):
        element = Gst.ElementFactory.make(name)
        if element is not None and element.find_property("device-path") and element.get_property("device-path") == device:
            post = name
            break
    if post is None:
        raise RuntimeError("No verified AMD VA postprocessor")
    conversion = f"{post} name=post ! video/x-raw(memory:VAMemory),format=NV12"
pipeline = Gst.parse_launch(
    f"pipewiresrc target-object={serial} keepalive-time=0 resend-last=false "
    f"! video/x-raw,width={width},height={height} ! {conversion} "
    f"! {factory} name=encoder rate-control=cbr bitrate={bitrate} key-int-max=60 b-frames=0 "
    f"! fakesink name=sink sync=false async=false"
)
encoder = pipeline.get_by_name("encoder")
assert encoder.get_property("device-path") == device
assert encoder.get_property("bitrate") == bitrate
if route == "va":
    assert pipeline.get_by_name("post").get_property("device-path") == device
loop = GLib.MainLoop()
errors = []
events = {"input": [], "output": []}
caps = {}
started = time.monotonic()
first = None
complete = False
cpu_start = time.process_time()
gpu_samples = []
gpu_path = Path("/sys/class/drm/renderD129/device/gpu_busy_percent")

def inspect(pad, info, kind):
    global first
    buf = info.get_buffer()
    if buf is None:
        return Gst.PadProbeReturn.OK
    now = time.monotonic()
    if kind == "output" and first is None:
        first = now
    if first is None or now-first < 15:
        events[kind].append((now, int(buf.pts), buf.get_size()))
        current = pad.get_current_caps()
        if current:
            caps[kind] = current.to_string()
    return Gst.PadProbeReturn.OK

encoder.get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, inspect, "input")
pipeline.get_by_name("sink").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, inspect, "output")
bus = pipeline.get_bus()
bus.add_signal_watch()
def message(_bus, msg):
    if msg.type == Gst.MessageType.ERROR:
        error, debug = msg.parse_error()
        errors.append(str(error) + " " + str(debug))
        loop.quit()
    elif msg.type == Gst.MessageType.EOS:
        errors.append("unexpected EOS")
        loop.quit()
bus.connect("message", message)
def tick():
    global complete
    now = time.monotonic()
    if first is not None:
        try:
            gpu_samples.append(int(gpu_path.read_text()))
        except (OSError, ValueError):
            pass
    if first is None and now-started >= 15:
        errors.append("first encoded buffer timeout")
    elif first is not None and now-first >= 15:
        complete = True
    else:
        return True
    loop.quit()
    return False
GLib.timeout_add(100, tick)
try:
    if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
        errors.append("state change failed")
        while True:
            msg = bus.pop_filtered(Gst.MessageType.ERROR)
            if msg is None:
                break
            message(bus, msg)
    else:
        loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
    bus.remove_signal_watch()
summary = {}
for kind, values in events.items():
    valid = [v for v in values if first is not None and first <= v[0] < first+15 and v[2] > 0]
    pts = {v[1] for v in valid if v[1] != Gst.CLOCK_TIME_NONE}
    buckets = [0]*15
    for v in valid:
        buckets[int(v[0]-first)] += 1
    summary[kind] = dict(buffers=len(valid), unique_pts=len(pts), fps=len(valid)/15,
                         bytes=sum(v[2] for v in valid), buckets=buckets)
passed = complete and not errors and caps.get("output", "").startswith("video/x-"+codec)
passed = passed and all(v["buffers"] >= 30 and v["unique_pts"] >= 25 and all(v["buckets"]) for v in summary.values())
va_memory = "memory:VAMemory" in caps.get("input", "")
if route == "va":
    passed = passed and va_memory
report = dict(route=route, bitrate_kbps=bitrate, repeat=int(repeat),
              actual_mbps=summary["output"]["bytes"]*8/15/1e6,
              cpu_seconds=time.process_time()-cpu_start,
              gpu_busy_mean=sum(gpu_samples)/len(gpu_samples) if gpu_samples else None,
              va_memory_negotiated=va_memory,
              status="VERIFIED" if passed else "PARTIALLY_VERIFIED", factory=factory,
              device_path=device, codec=codec, serial=serial, resolution=expected,
              caps=caps, metrics=summary, errors=errors, zero_copy_verified=False,
              screen_content_saved=False)
Path(destination).write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
sys.exit(0 if passed else 1)

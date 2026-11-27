"""Encode only the owned virtual display, discard encoded payload."""
import json
import os
import sys
import time
from pathlib import Path

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstAllocators", "1.0")
from gi.repository import Gst, GLib, GstAllocators

serial, width, height, mode, destination, barrier, duration = sys.argv[1:]
duration = int(duration)
assert duration == 300
control = Path(destination + '.control.json')
acks = []
last_seq = -1
barrier = Path(barrier)
window_start = None
window_end = None
codec, route, rate, stage, memory, interval = mode.split('-')
assert memory in ('default', 'dma', 'drm')
assert stage in ('raw', 'convert', 'encode', 'queue')
assert stage != 'queue' or route == 'va'
assert route in ('cpu', 'va') and rate in ('2000', '4000', '6000', '8000', '12000', '16000') and interval in ('16', '20', '25', '33', '66', '100', '200')
bitrate = int(rate)
assert serial.isdecimal() and int(serial) > 0
assert codec in ("h264", "h265")
expected = (int(width), int(height))
device = "/dev/dri/renderD129"
assert Path("/sys/class/drm/renderD129/device/vendor").read_text().strip() == "0x1002"
os.environ["LIBVA_DRIVER_NAME"] = "radeonsi"
from sandbox_audit import inspect_own_fds
assert sorted(os.listdir("/dev/dri")) == ["renderD129"]
assert not list(Path("/dev").glob("nvidia*"))
inspect_own_fds()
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
if route == "va" and stage != "raw":
    post = None
    for name in ("varenderD129postproc", "vapostproc"):
        element = Gst.ElementFactory.make(name)
        if element is not None and element.find_property("device-path") and element.get_property("device-path") == device:
            post = name
            break
    if post is None:
        raise RuntimeError("No verified AMD VA postprocessor")
    conversion = f"{post} name=post ! video/x-raw(memory:VAMemory),format=NV12"
source_caps = "video/x-raw"
if memory != "default":
    source_caps += "(memory:DMABuf)"
if memory == "drm":
    source_caps += ",format=DMA_DRM"
description = f"pipewiresrc name=source target-object={serial} keepalive-time=0 resend-last=false ! {source_caps},width={width},height={height}"
if stage == "queue":
    description += " ! queue name=bounded max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream"
if stage != "raw":
    description += f" ! {conversion}"
if stage in ("encode", "queue"):
    description += f" ! {factory} name=encoder rate-control=cbr bitrate={bitrate} key-int-max=60 b-frames=0"
description += " ! fakesink name=sink sync=false async=false"
try:
    pipeline = Gst.parse_launch(description)
except GLib.Error as exc:
    report = dict(status="PARTIALLY_VERIFIED", errors=[str(exc)], stage=stage,
                  route=route, memory=memory, pipeline=description,
                  dmabuf_verified=False, zero_copy_verified=False)
    Path(destination).write_text(json.dumps(report, indent=2))
    sys.exit(1)
encoder = pipeline.get_by_name("encoder")
if encoder is not None:
    assert encoder.get_property("device-path") == device
    assert encoder.get_property("bitrate") == bitrate
if route == "va" and stage != "raw":
    assert pipeline.get_by_name("post").get_property("device-path") == device
loop = GLib.MainLoop()
errors = []
events = {"source": [], "output": []}
if encoder is not None:
    events["input"] = []
segments = {}
memory_counts = {}
source_memory = []
caps_history = {}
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
    if window_end is None or now < window_end:
        event = pad.get_sticky_event(Gst.EventType.SEGMENT, 0)
        running = int(Gst.CLOCK_TIME_NONE)
        if event is not None:
            seg = event.parse_segment()
            if seg.format == Gst.Format.TIME:
                running = int(seg.to_running_time(Gst.Format.TIME, buf.pts))
                segments[kind] = {key: getattr(seg, key) for key in ("start","stop","time","base","offset","rate","applied_rate")}
        events[kind].append((now, int(buf.pts), buf.get_size(), running, int(buf.dts)))
        types = []
        for i in range(buf.n_memory()):
            mem = buf.peek_memory(i)
            if GstAllocators.is_dmabuf_memory(mem):
                kind_name = "DMABUF"
            elif GstAllocators.is_fd_memory(mem):
                kind_name = "FD_MEMORY"
            elif mem.is_type("SystemMemory"):
                kind_name = "SYSTEM"
            else:
                kind_name = mem.allocator.mem_type if mem.allocator else "UNKNOWN"
            types.append(kind_name)
        key = "+".join(types) or "EMPTY"
        counts = memory_counts.setdefault(kind, {})
        counts[key] = counts.get(key, 0) + 1
        if kind == "source":
            source_memory.append((now, bool(types) and all(t == "DMABUF" for t in types)))
        current = pad.get_current_caps()
        if current:
            caps[kind] = current.to_string()
            history = caps_history.setdefault(kind, [])
            if caps[kind] not in history:
                history.append(caps[kind])
    return Gst.PadProbeReturn.OK

pipeline.get_by_name("source").get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, inspect, "source")
if encoder is not None:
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
    global complete, window_start, window_end, last_seq
    now = time.monotonic()
    try:
        inspect_own_fds()
    except (OSError,RuntimeError) as exc:
        errors.append("GPU FD audit: "+repr(exc))
        loop.quit()
        return False
    if first is not None and not Path(destination+".ready").exists():
        Path(destination+".ready").write_text("ready")
    if window_start is None and barrier.exists():
        window_start = float(barrier.read_text())
        window_end = window_start + duration
    if window_start is not None and now >= window_start and first is not None:
        try:
            gpu_samples.append(int(gpu_path.read_text()))
        except (OSError, ValueError):
            pass
    if control.exists():
        try:
            command = json.loads(control.read_text())
            seq = command["seq"]
            if seq > last_seq:
                requested = command["kbps"]
                assert requested in (2000, 6000, 8000)
                assert int(encoder.find_property("bitrate").flags) & int(Gst.PARAM_MUTABLE_PLAYING)
                encoder.set_property("bitrate", requested)
                actual = int(encoder.get_property("bitrate"))
                assert actual == requested
                _, state, _ = pipeline.get_state(0)
                assert state == Gst.State.PLAYING
                ack = dict(seq=seq, kbps=actual, pid=os.getpid(), monotonic=now)
                acks.append(ack)
                path = Path(destination + ".encoder-ack.json")
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(ack))
                temp.replace(path)
                last_seq = seq
        except Exception as exc:
            errors.append("control: " + repr(exc))
            loop.quit()
            return False
    if first is None and now-started >= 20:
        errors.append("first buffer timeout")
    elif window_end is not None and now >= window_end:
        complete = True
    elif now-started >= duration+40:
        errors.append("common window timeout")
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
    valid = [v for v in values if window_start is not None and window_start <= v[0] < window_end]
    pts = {v[1] for v in valid if v[1] != Gst.CLOCK_TIME_NONE}
    buckets = [0]*duration
    for v in valid:
        buckets[int(v[0]-window_start)] += 1
    summary[kind] = dict(buffers=len(valid), unique_pts=len(pts), fps=len(valid)/duration,
                         bytes=sum(v[2] for v in valid), buckets=buckets)
passed = complete and not errors and caps.get("output", "").startswith("video/x-"+(codec if encoder is not None else "raw"))
passed = passed and all(v["buffers"] >= 30 and v["unique_pts"] >= 25 and all(v["buckets"]) for v in summary.values())
va_memory = "memory:VAMemory" in caps.get("input", caps.get("output", ""))
if route == "va" and stage != "raw":
    passed = passed and va_memory
dma_window = [is_dma for ts,is_dma in source_memory if window_start is not None and window_start <= ts < window_end]
dmabuf_verified = bool(dma_window) and all(dma_window) and "memory:DMABuf" in caps.get("source", "")
if memory != "default":
    passed = passed and dmabuf_verified
if memory == "drm":
    passed = passed and "DMA_DRM" in caps.get("source", "") and "drm-format" in caps.get("source", "")
def paired_latency(left, right, field):
    from collections import Counter
    import math
    if left not in events or right not in events:
        return None
    def window(kind):
        return [v for v in events[kind] if window_start is not None and window_start <= v[0] < window_end]
    a,b = window(left),window(right)
    ca,cb = Counter(v[field] for v in a),Counter(v[field] for v in b)
    lookup = {v[field]:v[0] for v in a if ca[v[field]] == 1 and v[field] != Gst.CLOCK_TIME_NONE}
    matches = sorted((v[0]-lookup[v[field]])*1000 for v in b if cb[v[field]] == 1 and v[field] in lookup and v[0]>=lookup[v[field]])
    coverage = len(matches)/len(b) if b else 0
    def q(f):
        return matches[max(0,math.ceil(f*len(matches))-1)] if matches and coverage >= .8 else None
    return dict(matches=len(matches), output_buffers=len(b), coverage=coverage, p50_ms=q(.5), p95_ms=q(.95), method="running_time" if field==3 else "raw_pts")
report = dict(route=route, bitrate_kbps=bitrate, interval_ms=int(interval),
              stage=stage, memory=memory, pipeline=description, segments=segments,
              window_start=window_start, window_end=window_end,
              memory_counts=memory_counts, caps_history=caps_history,
              source_dma_buffers=sum(dma_window), source_observed_buffers=len(dma_window),
              dmabuf_verified=dmabuf_verified,
              latency={method:dict(conversion=paired_latency("source","input",field),
                           encode=paired_latency("input","output",field),
                           combined=paired_latency("source","output",field))
                       for method,field in (("raw_pts",1),("running_time",3))},
              unique_output_fps=summary["output"]["unique_pts"]/duration,
              actual_mbps=summary["output"]["bytes"]*8/duration/1e6,
              cpu_seconds=time.process_time()-cpu_start,
              gpu_busy_mean=sum(gpu_samples)/len(gpu_samples) if gpu_samples else None,
              va_memory_negotiated=va_memory,
              status="VERIFIED" if passed else "PARTIALLY_VERIFIED", factory=factory,
              device_path=device, codec=codec, serial=serial, resolution=expected,
              caps=caps, metrics=summary, errors=errors, zero_copy_verified=False,
              screen_content_saved=False, control_acks=acks, pid=os.getpid())
Path(destination).with_suffix(".timestamps.json").write_text(json.dumps({"columns":["arrival_monotonic","pts","bytes","running_time","dts"],"events":events}, indent=2))
Path(destination).write_text(json.dumps(report, indent=2))
print(json.dumps(report), flush=True)
sys.exit(0 if passed else 1)

"""Inspect owned virtual-display buffers without mapping pixel data."""
import collections
import json
import signal
import sys
import time
from pathlib import Path

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstAllocators", "1.0")
from gi.repository import GLib, Gst, GstAllocators

def main():
    serial, width, height, mode, destination = sys.argv[1:]
    assert serial.isdecimal() and int(serial) > 0
    assert mode in {"default", "dmabuf"}
    expected = (int(width), int(height))
    Gst.init(None)
    capsfilter = " ! video/x-raw(memory:DMABuf)" if mode == "dmabuf" else " ! video/x-raw"
    pipeline = Gst.parse_launch(
        "pipewiresrc target-object=" + serial
        + " keepalive-time=0 resend-last=false"
        + capsfilter + " ! fakesink name=sink sync=false async=false"
    )
    loop = GLib.MainLoop()
    events = []
    errors = []
    caps_seen = set()
    start = None
    launched = time.monotonic()
    complete = False
    duration = 15
    def inspect(pad, info):
        nonlocal start
        try:
            buf = info.get_buffer()
            if buf is None:
                return Gst.PadProbeReturn.OK
            now = time.monotonic()
            if start is None:
                start = now
            if now - start >= duration:
                return Gst.PadProbeReturn.OK
            caps = pad.get_current_caps()
            if caps is not None:
                caps_seen.add(caps.to_string())
                structure = caps.get_structure(0)
                if (structure.get_value("width"), structure.get_value("height")) != expected:
                    raise ValueError("unexpected resolution")
            kinds = []
            for i in range(buf.n_memory()):
                mem = buf.peek_memory(i)
                kinds.append("DMABUF" if GstAllocators.is_dmabuf_memory(mem)
                             else "FD_MEMORY" if GstAllocators.is_fd_memory(mem)
                             else "SYSTEM_MEMORY" if mem.is_type("SystemMemory")
                             else "OTHER")
            events.append((now-start, int(buf.pts), buf.get_size(), kinds))
        except Exception as exc:
            errors.append(str(exc))
            GLib.idle_add(loop.quit)
        return Gst.PadProbeReturn.OK
    pipeline.get_by_name("sink").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, inspect)
    bus = pipeline.get_bus()
    bus.add_signal_watch()
    def message(_bus, msg):
        if msg.type == Gst.MessageType.ERROR:
            errors.append(str(msg.parse_error()[0]))
            loop.quit()
        elif msg.type == Gst.MessageType.EOS:
            errors.append("unexpected EOS")
            loop.quit()
    bus.connect("message", message)
    def tick():
        nonlocal complete
        now = time.monotonic()
        if start is None and now-launched >= 15:
            errors.append("first buffer timeout")
            loop.quit()
            return False
        if start is not None and now-start >= duration:
            complete = True
            loop.quit()
            return False
        return True
    def interrupted():
        errors.append("interrupted")
        loop.quit()
        return False
    GLib.timeout_add(100, tick)
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, interrupted)
    try:
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            errors.append("state change failed")
            while True:
                message = bus.pop_filtered(Gst.MessageType.ERROR)
                if message is None:
                    break
                error, debug = message.parse_error()
                errors.append(str(error))
                if debug:
                    errors.append(debug)
        else:
            loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
        bus.remove_signal_watch()
    positive = [e for e in events if e[2] > 0]
    pts = {e[1] for e in positive if e[1] != Gst.CLOCK_TIME_NONE}
    buckets = [0]*duration
    for e in positive:
        buckets[int(e[0])] += 1
    dma = sum(bool(e[3]) and all(k == "DMABUF" for k in e[3]) for e in positive)
    passed = (complete and not errors and bool(caps_seen) and len(positive) >= 30
              and len(pts) >= 25 and all(buckets)
              and (mode != "dmabuf" or dma == len(positive)))
    report = dict(mode=mode, serial=serial, status="VERIFIED" if passed else "PARTIALLY_VERIFIED",
                  buffers=len(positive), unique_pts=len(pts), duration_seconds=duration,
                  memory_types=dict(collections.Counter(k for e in positive for k in e[3])),
                  dmabuf_only_buffers=dma, caps=sorted(caps_seen), errors=errors,
                  buffers_per_second=buckets, pixel_data_mapped=False, screen_content_saved=False)
    Path(destination).write_text(json.dumps(report, indent=2))
    print(json.dumps(report), flush=True)
    return 0 if passed else 1

if __name__ == "__main__":
    sys.exit(main())

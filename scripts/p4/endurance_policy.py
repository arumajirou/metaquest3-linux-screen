"""Bounded experimental selection; never changes production configuration."""
import math
import statistics

BASE = (16, 66, 8000, 8000)
# Limited coordinate search, not exhaustive. First repeat baseline.
CANDIDATES = (BASE, (16,100,8000,4000), (16,200,8000,4000),
              (20,100,8000,4000), (25,100,8000,4000),
              (16,100,12000,4000), (16,100,8000,2000),
              (16,66,8000,4000))

def assess(report, config):
    rows = report.get("streams", [])
    reasons = []
    gpu = report.get("gpu_busy_mean")
    if report.get("status") != "VERIFIED" or len(rows) != 6 or {s["index"] for s in rows} != set(range(1,7)):
        reasons.append("functional")
    if gpu is None or not math.isfinite(gpu) or gpu > 85 or len(report.get("gpu_samples", [])) < 60:
        reasons.append("gpu")
    fg = next((s for s in rows if s["index"] == 2), {})
    fps = fg.get("unique_output_fps", 0)
    latency = fg.get("latency", {}).get("running_time", {}).get("combined") or {}
    p95 = latency.get("p95_ms")
    if p95 is None or latency.get("coverage",0) < .8:
        reasons.append("foreground_latency_missing")
    elif p95 > 50:
        reasons.append("foreground_latency_over_50ms")
    if fps < 30:
        reasons.append("foreground_fps")
    for s in rows:
        if not s.get("dmabuf_verified") or not s.get("va_memory_negotiated"):
            reasons.append("memory")
        if s["index"] != 2 and s.get("unique_output_fps",0) < max(4, .8*1000/config[1]):
            reasons.append("background_fps")
    return dict(config=list(config), accepted=not reasons, reasons=sorted(set(reasons)),
                foreground_fps=fps, foreground_p95=p95, gpu=gpu)

def rank(row):
    return (-row["foreground_fps"], row["foreground_p95"], row["gpu"])

def choose_confirmed(groups):
    eligible=[]
    for config, trials in groups:
        if len(trials)==3 and all(t["accepted"] for t in trials):
            eligible.append(dict(config=list(config), foreground_fps=statistics.median(t["foreground_fps"] for t in trials),
                                 foreground_p95=statistics.median(t["foreground_p95"] for t in trials),
                                 gpu=statistics.median(t["gpu"] for t in trials)))
    return min(eligible,key=rank) if eligible else None

def classify(winner, reference):
    if winner is None:
        return "KEEP_REFERENCE" if reference is not None else "NO_SAFE_CONFIG"
    if reference is None:
        return "FEASIBLE_REPLACEMENT"
    if tuple(winner["config"]) != BASE and rank(winner)<rank(reference):
        return "IMPROVED"
    return "KEEP_REFERENCE"

def assess_long(report, config, duration):
    decision=assess(report,config)
    reasons=set(decision["reasons"])
    samples=report.get("gpu_samples",[])
    if len(samples)<4*duration:
        reasons.add("gpu_sample_coverage")
    if report.get("duration")!=duration:
        reasons.add("duration")
    # Every stream must have a complete window and latency evidence.
    for s in report.get("streams",[]):
        lat=s.get("latency",{}).get("running_time",{}).get("combined") or {}
        if lat.get("p95_ms") is None or lat.get("coverage",0)<.8:
            reasons.add("stream_latency_missing")
        if len(s.get("metrics",{}).get("output",{}).get("buckets",[]))!=duration:
            reasons.add("window")
        if s.get("window_start") is None or s.get("window_end") is None or s["window_end"]-s["window_start"]!=duration:
            reasons.add("window")
    decision.update(accepted=not reasons,reasons=sorted(reasons),duration=duration)
    return decision

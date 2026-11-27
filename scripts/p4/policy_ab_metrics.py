"""Compare observed runs only; do not extrapolate a policy from fixed traces."""
from collections import Counter
from math import ceil
from statistics import mean

def phase_stats(events,begin,end):
    seconds=end-begin
    def window(key):
        return [v for v in events[key] if begin<=v[0]<end]
    output=window("output")
    def latency(key):
        source=window(key)
        ca=Counter(v[3] for v in source)
        cb=Counter(v[3] for v in output)
        lookup={v[3]:v[0] for v in source if ca[v[3]]==1 and v[3]!=2**64-1}
        matched=sorted((v[0]-lookup[v[3]])*1000 for v in output if cb[v[3]]==1 and v[3] in lookup and v[0]>=lookup[v[3]])
        coverage=len(matched)/len(output) if output else 0
        return dict(coverage=coverage,p95_ms=matched[ceil(.95*len(matched))-1] if matched and coverage>=.8 else None)
    return dict(fps=len({v[1] for v in output if v[1]!=2**64-1})/seconds,
                mbps=sum(v[2] for v in output)*8/seconds/1e6,
                combined=latency("source"),encode=latency("input"))

def summarize(report):
    gpu=report["gpu_samples"]
    phases=report["phase_metrics"]
    fg=[(p["seconds"],next(s for s in p["streams"] if s["index"]==p["foreground"])) for p in phases]
    transitions=report["transitions"]
    seconds=sum(t for t,_ in fg)
    levels={"NORMAL":0,"REDUCED":1,"DEGRADED":2}
    changes=[levels[b["profile"]]-levels[a["profile"]] for a,b in zip(transitions,transitions[1:]) if a["profile"]!=b["profile"]]
    return dict(gpu_mean=mean(gpu) if gpu else None,gpu_above85=sum(v>85 for v in gpu)/len(gpu) if gpu else None,
        gpu_above95=sum(v>95 for v in gpu)/len(gpu) if gpu else None,
        gpu_samples=len(gpu),stable_seconds=seconds,
        foreground_weighted_fps=sum(t*s["fps"] for t,s in fg)/seconds if seconds else None,
        foreground_min_fps=min((s["fps"] for _,s in fg),default=None),
        foreground_worst_phase_p95=max((s["combined"]["p95_ms"] for _,s in fg if s["combined"]["p95_ms"] is not None),default=None),
        foreground_latency_valid_phases=sum(s["combined"]["p95_ms"] is not None for _,s in fg),
        foreground_phases=len(fg),aggregate_mbps=report["aggregate_mbps"],
        mode_changes=len(changes),reversals=sum(a*b<0 for a,b in zip(changes,changes[1:])),
        full_recovery=report["live_recovery_observed"],production_changed=False)

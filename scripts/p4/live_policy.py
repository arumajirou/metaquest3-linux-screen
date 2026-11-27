"""Bounded hysteresis; actual GPU samples, no synthetic load in live run."""
from collections import deque

def settings(profile, foreground):
    assert profile in ("NORMAL","REDUCED","DEGRADED")
    if foreground:
        return (25,6000) if profile=="DEGRADED" else (16,8000)
    return (100 if profile=="NORMAL" else 200,2000)

class Policy:
    def __init__(self):
        self.profile="NORMAL"
        self.samples=deque()
        self.changed=None
        self.low_since=None
        self.last=None
    def update(self, now, gpu):
        if gpu is None or not 0<=gpu<=100:
            raise RuntimeError("missing/invalid GPU telemetry")
        if self.last is not None and (now<=self.last or now-self.last>2):
            raise RuntimeError("GPU telemetry time gap")
        self.last=now
        if self.changed is None:
            self.changed=now
        self.samples.append((now,gpu))
        while self.samples and self.samples[0][0]<now-10:
            self.samples.popleft()
        mean=sum(v for _,v in self.samples)/len(self.samples)
        if len(self.samples)<45:
            return self.profile
        if mean<75:
            if self.low_since is None:
                self.low_since=now
        else:
            self.low_since=None
        if now-self.changed<10:
            return self.profile
        levels=("NORMAL","REDUCED","DEGRADED")
        i=levels.index(self.profile)
        new=i
        if mean>85:
            new=min(2,i+1)
        elif self.low_since is not None and now-self.low_since>=30:
            new=max(0,i-1)
        if new!=i:
            self.profile=levels[new]
            self.changed=now
            self.low_since=None
        return self.profile

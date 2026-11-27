"""Bounded hysteresis; actual GPU samples, no synthetic load in live run."""
from collections import deque

def settings(profile, foreground):
    assert profile in ("NORMAL","REDUCED","DEGRADED")
    if foreground:
        return (25,6000) if profile=="DEGRADED" else (16,8000)
    return (100 if profile=="NORMAL" else 200,2000)

class Policy:
    def __init__(self, config=(10,85,75,30,10)):
        self.window,self.high,self.low,self.recovery,self.dwell=config
        assert 5<=self.window<=15 and 70<=self.low<=80 and self.low+5<=self.high<=85
        assert 10<=self.recovery<=45 and 10<=self.dwell<=20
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
        while self.samples and self.samples[0][0]<now-self.window:
            self.samples.popleft()
        mean=sum(v for _,v in self.samples)/len(self.samples)
        if len(self.samples)<max(1,int(self.window*4.5)):
            return self.profile
        if mean<self.low:
            if self.low_since is None:
                self.low_since=now
        else:
            self.low_since=None
        if now-self.changed<self.dwell:
            return self.profile
        levels=("NORMAL","REDUCED","DEGRADED")
        i=levels.index(self.profile)
        new=i
        if mean>self.high:
            new=min(2,i+1)
        elif self.low_since is not None and now-self.low_since>=self.recovery:
            new=max(0,i-1)
        if new!=i:
            self.profile=levels[new]
            self.changed=now
            self.low_since=None
        return self.profile

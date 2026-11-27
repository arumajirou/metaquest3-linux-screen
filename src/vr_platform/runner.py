"""Fixed read-only command policy; not an operating-system sandbox."""

import subprocess  # nosec B404
import time
from dataclasses import dataclass
from typing import Literal

Probe = Literal["kernel", "gpu"]


@dataclass(frozen=True)
class ProbeResult:
    probe: str
    status: str
    returncode: int | None
    runtime_ms: float
    timeout: bool
    exception_type: str | None


def run_probe(probe: Probe) -> ProbeResult:
    commands = {
        "kernel": ("/usr/bin/uname", "-r"),
        "gpu": ("/usr/bin/nvidia-smi", "-L"),
    }
    if probe not in commands:
        raise ValueError("probe denied")
    t0 = time.monotonic()
    try:
        result = subprocess.run(  # nosec B603
            commands[probe],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
            timeout=5,
            check=False,
        )
    except subprocess.TimeoutExpired:
        elapsed = (time.monotonic() - t0) * 1000
        return ProbeResult(probe, "TIMEOUT", None, elapsed, True, "TimeoutExpired")
    except OSError:
        elapsed = (time.monotonic() - t0) * 1000
        return ProbeResult(probe, "UNAVAILABLE", None, elapsed, False, "OSError")
    elapsed = (time.monotonic() - t0) * 1000
    return ProbeResult(
        probe,
        "OK" if result.returncode == 0 else "FAILED",
        result.returncode,
        elapsed,
        False,
        None,
    )

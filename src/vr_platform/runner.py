"""Fixed read-only command policy; not an operating-system sandbox."""

import subprocess  # nosec B404
from dataclasses import dataclass
from typing import Literal

Probe = Literal["kernel", "gpu"]


@dataclass(frozen=True)
class ProbeResult:
    probe: str
    status: str
    returncode: int | None


def run_probe(probe: Probe) -> ProbeResult:
    commands = {
        "kernel": ("/usr/bin/uname", "-r"),
        "gpu": ("/usr/bin/nvidia-smi", "-L"),
    }
    if probe not in commands:
        raise ValueError("probe denied")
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
        return ProbeResult(probe, "TIMEOUT", None)
    except OSError:
        return ProbeResult(probe, "UNAVAILABLE", None)
    return ProbeResult(
        probe, "OK" if result.returncode == 0 else "FAILED", result.returncode
    )

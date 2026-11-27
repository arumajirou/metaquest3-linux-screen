"""Read-only probes and an isolated, temporary JSON transaction prototype."""

import hashlib
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Gpu:
    pci: str
    vendor: str
    role: str


def discover_gpus(root: Path = Path("/sys/bus/pci/devices")) -> list[Gpu]:
    result = []
    for device in sorted(root.iterdir()):
        try:
            if not (device / "class").read_text().strip().startswith("0x03"):
                continue
            vendor = (device / "vendor").read_text().strip()
        except OSError:
            continue
        role = {"0x1002": "AMD_CANDIDATE", "0x10de": "NVIDIA_RESERVED"}.get(
            vendor, "UNKNOWN"
        )
        result.append(Gpu(device.name, vendor, role))
    return result


def mask(text: str) -> str:
    """Best-effort masking; never treat arbitrary output as safe to export."""
    return re.sub(
        r"(?i)(\b(?:pin|password|secret|token|cookie|api[_-]?key|authorization)"
        r"\s*[=:]\s*)[^\r\n]+",
        r"\1[REDACTED]",
        text,
    )


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def health(runtime: Path) -> dict[str, str]:
    try:
        present = stat.S_ISSOCK((runtime / "wivrn/comp_ipc").lstat().st_mode)
    except OSError:
        present = False
    return {
        "ipc": "PRESENT" if present else "MISSING",
        "session": "UNKNOWN",
        "hardware_verified": "NO",
    }


class FixtureTransaction:
    """Owns a temporary directory; deliberately cannot accept production paths."""

    def __init__(self) -> None:
        self._temp = tempfile.TemporaryDirectory(prefix="vr-fixture-")
        self._root = Path(self._temp.name)
        self._target = self._root / "config.json"
        self._original = b'{"encoder":"vaapi","codec":"h265"}\n'
        self._target.write_bytes(self._original)
        self._backup = self._root / "backup.json"
        self._backup.write_bytes(self._original)
        self._expected = digest(self._original)

    def close(self) -> None:
        self._temp.cleanup()

    def read(self) -> bytes:
        return self._target.read_bytes()

    def _replace(self, data: bytes) -> None:
        with tempfile.NamedTemporaryFile(dir=self._root, delete=False) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            name = stream.name
        os.replace(name, self._target)

    def apply(self, codec: str, *, approved: bool, health_ok: bool) -> str:
        if codec not in {"h264", "h265"} or not approved:
            raise ValueError("policy denied")
        if digest(self.read()) != self._expected:
            raise ValueError("configuration drift")
        backup = self._backup.read_bytes()
        if digest(backup) != digest(self._original):
            raise ValueError("backup integrity failure")
        candidate = json.dumps({"encoder": "vaapi", "codec": codec}).encode()
        self._replace(candidate)
        if not health_ok:
            self._replace(backup)
            self._expected = digest(backup)
            return "ROLLED_BACK"
        self._expected = digest(candidate)
        return "ACCEPTED"

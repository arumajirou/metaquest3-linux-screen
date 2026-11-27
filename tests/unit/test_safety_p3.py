"""Fixture-only tests; no live GPU or VR mutation."""

from pathlib import Path
from typing import cast

import pytest

from vr_platform.runner import Probe, run_probe
from vr_platform.safety import FixtureTransaction, discover_gpus, health, mask


def test_gpu(tmp_path: Path) -> None:
    for pci, vendor in [("0000:71:00.0", "0x1002"), ("0000:01:00.0", "0x10de")]:
        device = tmp_path / pci
        device.mkdir()
        (device / "vendor").write_text(vendor)
        (device / "class").write_text("0x030000")
    assert [gpu.role for gpu in discover_gpus(tmp_path)] == [
        "NVIDIA_RESERVED",
        "AMD_CANDIDATE",
    ]


def test_mask() -> None:
    assert mask("PIN=123456\ntoken: abc") == "PIN=[REDACTED]\ntoken: [REDACTED]"


def test_health(tmp_path: Path) -> None:
    assert health(tmp_path)["ipc"] == "MISSING"
    assert health(tmp_path)["session"] == "UNKNOWN"


def test_denied_command() -> None:
    with pytest.raises(ValueError):
        run_probe(cast(Probe, "arbitrary"))


@pytest.mark.parametrize("ok", [True, False])
def test_transaction(ok: bool) -> None:
    tx = FixtureTransaction()
    try:
        original = tx.read()
        result = tx.apply("h264", approved=True, health_ok=ok)
        assert result == ("ACCEPTED" if ok else "ROLLED_BACK")
        assert (tx.read() == original) is not ok
    finally:
        tx.close()


def test_denied_transaction() -> None:
    tx = FixtureTransaction()
    try:
        original = tx.read()
        with pytest.raises(ValueError):
            tx.apply("h264", approved=False, health_ok=True)
        assert tx.read() == original
    finally:
        tx.close()

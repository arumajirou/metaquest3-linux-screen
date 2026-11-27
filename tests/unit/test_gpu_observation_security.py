"""Regression checks for conservative GPU observation."""

import os
from pathlib import Path

import pytest

from vr_platform import diagnostics as d


def make_process(
    root: Path,
    comm: str = "wivrn-server",
    executable: str = "/app/bin/wivrn-server",
) -> Path:
    proc = root / "1234"
    proc.mkdir()
    (proc / "comm").write_text(comm)
    (proc / "exe").symlink_to(executable)
    (proc / "fd").mkdir()
    return proc


def redirect_proc(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
) -> None:
    original = Path.glob

    def fake_glob(self, pattern, *args, **kwargs):
        if self == Path("/proc"):
            return original(root, pattern, *args, **kwargs)
        return original(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "glob", fake_glob)


def test_amd_render_node(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = make_process(tmp_path)
    (proc / "fd/1").symlink_to("/dev/dri/renderD200")

    redirect_proc(monkeypatch, tmp_path)
    monkeypatch.setattr(d, "_drm_vendor", lambda _: "0x1002")

    result = d._observe_vr_devices(os.getuid())

    assert result["status"] == "OBSERVED"
    assert result["drm_access"] == ["renderD200"]
    assert result["nvidia_device_access_detected"] is False


def test_nvidia_render_node_without_nvidia_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = make_process(tmp_path)
    (proc / "fd/1").symlink_to("/dev/dri/renderD201")

    redirect_proc(monkeypatch, tmp_path)
    monkeypatch.setattr(d, "_drm_vendor", lambda _: "0x10de")

    result = d._observe_vr_devices(os.getuid())

    assert result["nvidia_access"] == ["renderD201"]
    assert result["nvidia_device_access_detected"] is True


def test_unknown_vendor_is_not_safe_negative(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = make_process(tmp_path)
    (proc / "fd/1").symlink_to("/dev/dri/renderD202")

    redirect_proc(monkeypatch, tmp_path)
    monkeypatch.setattr(d, "_drm_vendor", lambda _: None)

    result = d._observe_vr_devices(os.getuid())

    assert result["status"] == "PARTIAL"
    assert result["unknown_vendor_count"] == 1
    assert result["nvidia_device_access_detected"] is None


def test_permission_error_is_not_unused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = make_process(tmp_path)
    descriptor = proc / "fd/1"
    descriptor.symlink_to("/dev/dri/renderD203")

    redirect_proc(monkeypatch, tmp_path)

    original = Path.readlink

    def denied(self):
        if self == descriptor:
            raise PermissionError("fixture")
        return original(self)

    monkeypatch.setattr(Path, "readlink", denied)

    result = d._observe_vr_devices(os.getuid())

    assert result["status"] == "PARTIAL"
    assert result["permission_errors"] == 1
    assert result["nvidia_device_access_detected"] is None


def test_unrelated_apprun_rejected(tmp_path: Path) -> None:
    proc = make_process(
        tmp_path,
        "AppRun",
        "/opt/other-app/bin/program",
    )

    assert not d._verified_vr_process(proc, os.getuid())


def test_wayvr_apprun_accepted(tmp_path: Path) -> None:
    proc = make_process(
        tmp_path,
        "AppRun",
        "/opt/wayvr/usr/bin/wayvr",
    )

    assert d._verified_vr_process(proc, os.getuid())


def test_different_uid_rejected(tmp_path: Path) -> None:
    proc = make_process(tmp_path)

    assert not d._verified_vr_process(
        proc,
        os.getuid() + 1,
    )


def test_no_process_is_unknown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redirect_proc(monkeypatch, tmp_path)

    result = d._observe_vr_devices(os.getuid())

    assert result["status"] == "UNKNOWN"
    assert result["nvidia_device_access_detected"] is None


def test_native_nvidia_device(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = make_process(tmp_path)
    (proc / "fd/1").symlink_to("/dev/nvidia0")

    redirect_proc(monkeypatch, tmp_path)

    result = d._observe_vr_devices(os.getuid())

    assert result["nvidia_access"] == ["nvidia0"]
    assert result["nvidia_device_access_detected"] is True

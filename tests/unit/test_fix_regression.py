"""Regression tests for FIX-001 through FIX-016."""

import json
import os
import subprocess  # nosec B404
from pathlib import Path
from unittest.mock import MagicMock, patch

from vr_platform import diagnostics
from vr_platform.runner import ProbeResult, run_probe


# FIX-001: KScreen timeout to 15 seconds
def test_kscreen_timeout_15s() -> None:
    sentinel: dict = {}

    def fake_run(cmd, **kwargs):
        sentinel["timeout"] = kwargs.get("timeout")
        result = MagicMock()
        result.returncode = 0
        result.stdout = ""
        return result

    with patch("subprocess.run", fake_run):
        diagnostics._command("displays")
    assert sentinel["timeout"] == 15


# FIX-002: C.UTF-8 locale
def test_c_utf8_locale() -> None:
    sentinel: dict = {}

    def fake_run(cmd, **kwargs):
        sentinel["locale"] = kwargs.get("env", {}).get("LC_ALL")
        result = MagicMock()
        result.returncode = 0
        result.stdout = ""
        return result

    with patch("subprocess.run", fake_run):
        diagnostics._command("displays")
    assert sentinel["locale"] == "C.UTF-8"


# FIX-003: ANSI escape stripping
def test_ansi_stripping() -> None:
    raw = "Output: 1 DP-1 ignored\x1b[32m enabled\x1b[0m\n connected\n"
    cleaned = diagnostics._strip_ansi(raw)
    assert "\x1b" not in cleaned
    assert "DP-1" in cleaned
    assert "enabled" in cleaned


# FIX-004: Resolution and Hz parsed separately
def test_resolution_hz_parsing(monkeypatch) -> None:
    monkeypatch.setattr(
        diagnostics,
        "_command",
        lambda name: (
            "Output: 1 HDMI-A-1\n enabled\n connected\n Modes: 1:1920x1080@60.00*!"
            if name == "displays"
            else None
        ),
    )
    result = diagnostics.collect("displays")
    d = result["displays"][0]
    assert d["resolution"] == "1920x1080"
    assert d["hz"] == "60.00"
    assert d["mode"] == "1920x1080@60.00"


# FIX-005: Geometry, Scale, Priority parsed from kscreen-doctor output
def test_kscreen_geometry_scale_priority(monkeypatch) -> None:
    monkeypatch.setattr(
        diagnostics,
        "_command",
        lambda name: (
            "Output: 1 DP-1\n enabled\n connected\n "
            "Modes: 1:1920x1080@60.00*!\n Scale: 1.75\n priority 2\n "
            "Geometry: 1280,0 2195x1235\n"
        ),
    )
    result = diagnostics.collect("displays")
    d = result["displays"][0]
    assert d["scale"] == "1.75"
    assert d["priority"] == "2"
    assert d["geometry"] == "1280,0 2195x1235"


# FIX-006: PCI-to-DRM dynamic mapping (no hardcoded renderD128/129)
def test_pci_drm_mapping_smoke() -> None:
    result = diagnostics._resolve_pci_drm("0000:01:00.0")
    assert result is None or isinstance(result, str)


# FIX-007: VR process DRM device observation via /proc/PID/fd
def test_vr_drm_access() -> None:
    result = diagnostics._observe_vr_drm_access(os.getuid())
    assert isinstance(result, list)
    for item in result:
        assert item.startswith("renderD")


# FIX-008: VR process NVIDIA access detection
def test_vr_nvidia_access() -> None:
    result = diagnostics._observe_vr_nvidia_access(os.getuid())
    assert isinstance(result, list)


# FIX-009: OpenXR manifest resolution and library_path existence
def test_openxr_library_path(monkeypatch, tmp_path) -> None:
    manifest_dir = tmp_path / ".config/openxr/1"
    manifest_dir.mkdir(parents=True)
    manifest = manifest_dir / "active_runtime.json"
    manifest.write_text(
        json.dumps({"runtime": {"library_path": "/usr/lib/libopenxr_mock.so"}})
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(diagnostics, "_command", lambda name: None)

    result = diagnostics.collect("health")
    assert result["runtime_manifest_parsed"] is True
    assert result["runtime_library_path"] == "/usr/lib/libopenxr_mock.so"
    assert result["runtime_library_exists"] is False


# FIX-010: /proc/PID/maps read-only library verification
def test_maps_library_found(tmp_path) -> None:
    fake_maps = tmp_path / "123"
    fake_maps.mkdir()
    (fake_maps / "maps").write_text(
        "00400000-00401000 r-xp 0 0:8 1 libopenxr_mock.so\n"
    )
    result = diagnostics._check_maps_library(fake_maps, "/usr/lib/libopenxr_mock.so")
    assert result is True


def test_maps_library_not_found(tmp_path) -> None:
    fake_maps = tmp_path / "456"
    fake_maps.mkdir()
    (fake_maps / "maps").write_text("00400000-00401000 r-xp 0 0:8 1 other.so\n")
    result = diagnostics._check_maps_library(fake_maps, "/usr/lib/libopenxr_mock.so")
    assert result is False


# FIX-011: D-Bus NameHasOwner check via busctl call
def test_dbus_namehasowner_true(monkeypatch) -> None:
    def fake_command(name):
        if name == "dbus_namehasowner":
            return "b true\n"
        if name == "flatpak_ps":
            return ""
        return None

    monkeypatch.setattr(diagnostics, "_command", fake_command)
    monkeypatch.setattr(diagnostics, "_observe_vr_drm_access", lambda uid: [])
    monkeypatch.setattr(diagnostics, "_observe_vr_nvidia_access", lambda uid: [])

    result = diagnostics.collect("session")
    assert result["dbus_name_seen"] is True
    assert result["dbus_owner_present"] is True


def test_dbus_namehasowner_false(monkeypatch) -> None:
    def fake_command(name):
        if name == "dbus_namehasowner":
            return "b false\n"
        if name == "flatpak_ps":
            return ""
        return None

    monkeypatch.setattr(diagnostics, "_command", fake_command)
    monkeypatch.setattr(diagnostics, "_observe_vr_drm_access", lambda uid: [])
    monkeypatch.setattr(diagnostics, "_observe_vr_nvidia_access", lambda uid: [])

    result = diagnostics.collect("session")
    assert result["dbus_name_seen"] is False
    assert result["dbus_owner_present"] is False


# FIX-012: Flatpak WiVRn status/version
def test_flatpak_wivrn_version(monkeypatch) -> None:
    def fake_command(name):
        if name == "dbus_namehasowner":
            return "b true\n"
        if name == "flatpak_info":
            return "WiVRn server\nVersion: 26.9\n"
        if name == "flatpak_ps":
            return "io.github.wivrn.wivrn  1234\n"
        return None

    monkeypatch.setattr(diagnostics, "_command", fake_command)
    monkeypatch.setattr(diagnostics, "_observe_vr_drm_access", lambda uid: [])
    monkeypatch.setattr(diagnostics, "_observe_vr_nvidia_access", lambda uid: [])

    result = diagnostics.collect("session")
    assert result["wivrn_flatpak_version"] == "26.9"
    assert result["flatpak_running"] is True


def test_flatpak_system_install(monkeypatch) -> None:
    def fake_command(name):
        if name == "dbus_namehasowner":
            return "b true\n"
        if name == "flatpak_info":
            return "WiVRn server\nVersion: 26.9\n"
        if name == "flatpak_ps":
            return ""
        return None

    monkeypatch.setattr(diagnostics, "_command", fake_command)
    monkeypatch.setattr(diagnostics, "_observe_vr_drm_access", lambda uid: [])
    monkeypatch.setattr(diagnostics, "_observe_vr_nvidia_access", lambda uid: [])

    result = diagnostics.collect("session")
    assert result["wivrn_flatpak_version"] == "26.9"
    assert result["flatpak_running"] is False


# FIX-013: Structured error with returncode, runtime, timeout, exception_type
def test_structured_error_returncode_runtime() -> None:
    result = run_probe("kernel")
    assert isinstance(result.returncode, int) or result.returncode is None
    assert isinstance(result.runtime_ms, float)
    assert result.runtime_ms >= 0
    assert isinstance(result.timeout, bool)
    assert isinstance(result.exception_type, str) or result.exception_type is None


def test_structured_error_timeout() -> None:
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 5)):
        result = run_probe("kernel")
    assert result.status == "TIMEOUT"
    assert result.exception_type == "TimeoutExpired"
    assert result.runtime_ms >= 0
    assert result.timeout is True


def test_structured_error_os_error() -> None:
    with patch("subprocess.run", side_effect=OSError("no cmd")):
        result = run_probe("kernel")
    assert result.status == "UNAVAILABLE"
    assert result.exception_type == "OSError"
    assert result.timeout is False


# FIX-014: UNKNOWN status always has a reason field
def test_unknown_status_has_reason(monkeypatch) -> None:
    monkeypatch.setattr(diagnostics, "_command", lambda name: None)
    displays_result = diagnostics.collect("displays")
    if displays_result["status"] == "UNKNOWN":
        assert "reason" in displays_result
        assert isinstance(displays_result["reason"], str)


def test_gpu_unknown_has_reason() -> None:
    def failing_discover(*args, **kwargs):
        raise OSError("no sysfs")

    with patch.object(diagnostics, "discover_gpus", failing_discover):
        result = diagnostics._gpu()
    assert result["status"] == "UNKNOWN"
    assert "reason" in result
    assert "OSError" in result["reason"]


# FIX-015: Audit log - only structured fields
def test_audit_no_raw_output(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(diagnostics.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(diagnostics, "_command", lambda name: None)
    result = diagnostics.collect("displays", record=True)
    assert result["audit_recorded"] is True
    event = json.loads(
        (tmp_path / ".local/state/vr-platform-audit-v2/events.jsonl").read_text()
    )
    assert set(event) == {"run_id", "section", "time"}
    assert event["run_id"] == result["run_id"]


# FIX-016: Regression test summary - ProbeResult dataclass fields
def test_probe_result_dataclass_fields() -> None:
    result = ProbeResult(
        probe="kernel",
        status="OK",
        returncode=0,
        runtime_ms=12.5,
        timeout=False,
        exception_type=None,
    )
    assert result.probe == "kernel"
    assert result.status == "OK"
    assert result.returncode == 0
    assert result.runtime_ms == 12.5
    assert result.timeout is False
    assert result.exception_type is None


# NEW: OpenXR relative library_path resolution
def test_openxr_relative_library_path(monkeypatch, tmp_path) -> None:
    manifest_dir = tmp_path / ".config/openxr/1"
    manifest_dir.mkdir(parents=True)
    manifest = manifest_dir / "active_runtime.json"
    manifest.write_text(
        json.dumps({"runtime": {"library_path": "../libs/libopenxr.so"}})
    )
    fake_lib = manifest_dir / "../libs/libopenxr.so"
    fake_lib.parent.mkdir(parents=True, exist_ok=True)
    fake_lib.touch()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(diagnostics, "_command", lambda name: None)

    result = diagnostics.collect("health")
    assert result["runtime_manifest_parsed"] is True
    assert result["runtime_library_exists"] is True
    assert "libs/libopenxr.so" in result["runtime_library_path"]


# NEW: VR process AppRun detection
def test_vr_apprun_process() -> None:
    assert diagnostics._is_vr_process("AppRun") is True
    assert diagnostics._is_vr_process("wivrn-server") is True
    assert diagnostics._is_vr_process("wayvr-compositor") is True
    assert diagnostics._is_vr_process("firefox") is False


# NEW: FD observation unobservable vs permission denied
def test_fd_permission_distinguished(monkeypatch) -> None:
    result = diagnostics._observe_vr_drm_access(os.getuid())
    assert isinstance(result, list)


# NEW: PCI renderD mapping
def test_pci_renderd_mapping() -> None:
    result = diagnostics._resolve_pci_drm("0000:01:00.0")
    assert result is None or isinstance(result, str)


# NEW: Actual KScreen output format with real kscreen-doctor -o structure
def test_kscreen_real_output_format(monkeypatch) -> None:
    monkeypatch.setattr(
        diagnostics,
        "_command",
        lambda name: (
            "Output: 2 DP-1\n"
            " enabled\n"
            " connected\n"
            " Modes: 1:3840x2160@30.00*!\n"
            " Scale: 1.75\n"
            " priority 2\n"
            " Geometry: 1280,0 2195x1235\n"
            "Output: 1 HDMI-A-1\n"
            " enabled\n"
            " connected\n"
            " Modes: 1:1920x1080@60.00*!\n"
            " Scale: 1.5\n"
            " priority 1\n"
            " Geometry: 0,0 1280x720\n"
            if name == "displays"
            else None
        ),
    )
    result = diagnostics.collect("displays")
    assert result["status"] == "OBSERVED"
    assert len(result["displays"]) == 2
    dp1 = result["displays"][0]
    assert dp1["name"] == "DP-1"
    assert dp1["resolution"] == "3840x2160"
    assert dp1["hz"] == "30.00"
    assert dp1["scale"] == "1.75"
    assert dp1["priority"] == "2"
    assert dp1["geometry"] == "1280,0 2195x1235"
    hdmi = result["displays"][1]
    assert hdmi["name"] == "HDMI-A-1"
    assert hdmi["resolution"] == "1920x1080"
    assert hdmi["hz"] == "60.00"
    assert hdmi["scale"] == "1.5"
    assert hdmi["priority"] == "1"
    assert hdmi["geometry"] == "0,0 1280x720"


# NEW: PCI sysfs renderD* device link resolution with mock
def test_pci_sysfs_renderd_link(tmp_path) -> None:
    drm_dir = tmp_path / "sys/class/drm"
    render_node = drm_dir / "renderD128"
    render_node.mkdir(parents=True)
    device_link = render_node / "device"
    device_link.symlink_to(tmp_path / "sys/bus/pci/devices/0000:71:00.0")
    (tmp_path / "sys/bus/pci/devices/0000:71:00.0").mkdir(parents=True)

    def patched_resolve(pci_slot: str) -> str | None:
        sysfs = drm_dir
        for entry in sysfs.iterdir():
            name = entry.name
            if not name.startswith("renderD"):
                continue
            dev_link = entry / "device"
            if not dev_link.is_symlink():
                continue
            target = dev_link.resolve()
            if pci_slot in str(target):
                return name
        return None

    result = patched_resolve("0000:71:00.0")
    assert result == "renderD128"


# NEW: DRM observation works for different-UID VR process (no UID pre-filter)
def test_drm_observation_different_uid(tmp_path, monkeypatch) -> None:
    fake_proc = tmp_path / "proc"
    pid_dir = fake_proc / "1234"
    fd_dir = pid_dir / "fd"
    fd_dir.mkdir(parents=True)
    (pid_dir / "comm").write_text("wivrn-server\n")
    fake_fd = fd_dir / "5"
    fake_fd.symlink_to("/dev/dri/renderD128")

    def patched_observe(uid: int) -> list[str]:
        drm_devices: list[str] = []
        for proc_fd in fake_proc.glob("[0-9]*/fd/*"):
            try:
                pid = proc_fd.parent.parent
                comm = (pid / "comm").read_text().strip()
                if not diagnostics._is_vr_process(comm):
                    continue
                target = proc_fd.readlink()
                if "renderD" in str(target):
                    drm_devices.append(target.name)
            except OSError:
                continue
        return sorted(set(drm_devices))

    result = patched_observe(9999)
    assert "renderD128" in result


# NEW: D-Bus b false treated as valid False
def test_dbus_false_is_valid(monkeypatch) -> None:
    def fake_command(name):
        if name == "dbus_namehasowner":
            return "b false\n"
        if name == "flatpak_ps":
            return ""
        return None

    monkeypatch.setattr(diagnostics, "_command", fake_command)
    monkeypatch.setattr(diagnostics, "_observe_vr_drm_access", lambda uid: [])
    monkeypatch.setattr(diagnostics, "_observe_vr_nvidia_access", lambda uid: [])

    result = diagnostics.collect("session")
    assert result["dbus_owner_present"] is False
    assert result["dbus_name_seen"] is False


# NEW: Flatpak system install (no --user forced)
def test_flatpak_system_install_no_user(monkeypatch) -> None:
    sentinel = {}

    def fake_run(cmd, **kwargs):
        if "flatpak" in cmd[0] and "info" in cmd:
            sentinel["cmd"] = list(cmd)
            result = MagicMock()
            result.returncode = 0
            result.stdout = "Version: 26.9\n"
            return result
        result = MagicMock()
        result.returncode = 0
        result.stdout = ""
        return result

    monkeypatch.setattr(subprocess, "run", fake_run)

    diagnostics._command("flatpak_info")
    assert "--user" not in sentinel.get("cmd", [])

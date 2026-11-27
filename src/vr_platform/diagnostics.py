"""Read-only Linux diagnostics; results are observations, not E2E proof."""

import json
import os
import re
import stat
import subprocess  # nosec B404
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from vr_platform.safety import discover_gpus

Result = dict[str, object]
SECTIONS = ("doctor", "gpu", "displays", "health", "session", "diagnostics", "audit")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]|\x1b\(\w")


def _strip_ansi(text: str) -> str:
    """Strip ANSI escape sequences from command output."""
    return _ANSI_RE.sub("", text)


def _command(name: str) -> str | None:
    commands = {
        "displays": ("/usr/bin/kscreen-doctor", "-o"),
        "ipc": ("/usr/bin/ss", "-xlH"),
        "dbus": ("/usr/bin/busctl", "--user", "list", "--no-pager"),
        "dbus_namehasowner": (
            "/usr/bin/busctl",
            "--user",
            "call",
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            "s",
            "io.github.wivrn.Server",
        ),
        "flatpak_info": (
            "/usr/bin/flatpak",
            "info",
            "io.github.wivrn.wivrn",
        ),
        "flatpak_ps": (
            "/usr/bin/flatpak",
            "ps",
        ),
    }
    if name not in commands:
        raise ValueError("unknown probe")
    try:
        result = subprocess.run(  # nosec B603
            commands[name],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            env={**os.environ, "LC_ALL": "C.UTF-8"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return _strip_ansi(result.stdout)


def _resolve_pci_drm(pci_slot: str) -> str | None:
    """Resolve DRM nodes using PCI identity."""
    root = Path("/sys/class/drm")

    for pattern in ("renderD*", "card*"):
        for entry in sorted(root.glob(pattern)):
            if not re.fullmatch(r"(renderD|card)\d+", entry.name):
                continue
            try:
                target = (entry / "device").resolve(strict=True)
                if target.name == pci_slot:
                    return entry.name
            except (OSError, RuntimeError):
                continue

    root = Path("/dev/dri/by-path")

    for kind in ("render", "card"):
        link = root / f"pci-{pci_slot}-{kind}"
        try:
            target = link.resolve(strict=True)
            if target.parent == Path("/dev/dri") and re.fullmatch(
                r"(renderD|card)\d+", target.name
            ):
                return target.name
        except (OSError, RuntimeError):
            continue

    return None


def _is_vr_process(comm: str) -> bool:
    """Check if a process name belongs to WiVRn or WayVR."""
    comm = comm.lower()
    return comm.startswith("wivrn") or comm.startswith("wayvr") or comm == "apprun"


def _verified_vr_process(proc: Path, uid: int) -> bool:
    if proc.stat().st_uid != uid:
        return False

    comm = (proc / "comm").read_text().strip().lower()

    if comm == "wivrn-server" or comm.startswith("wayvr"):
        return True

    if comm != "apprun":
        return False

    executable = (proc / "exe").readlink()
    return executable.name.lower() == "wayvr"


def _drm_vendor(node: str) -> str | None:
    if not re.fullmatch(r"(renderD|card)\d+", node):
        return None
    try:
        return (
            (Path("/sys/class/drm") / node / "device/vendor")
            .read_text()
            .strip()
            .lower()
        )
    except OSError:
        return None


def _observe_vr_devices(uid: int) -> Result:
    drm: set[str] = set()
    nvidia: set[str] = set()
    permission_errors = 0
    other_errors = 0
    error_counts: dict[str, int] = {}

    def record_error(stage: str, exc: OSError) -> None:
        key = f"{stage}:{type(exc).__name__}:{exc.errno}"
        error_counts[key] = error_counts.get(key, 0) + 1
    unknown_vendors = 0
    processes = 0

    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if not _verified_vr_process(proc, uid):
                continue
            processes += 1
            descriptors = list((proc / "fd").iterdir())
        except PermissionError:
            permission_errors += 1
            continue
        except OSError as exc:
            other_errors += 1
            record_error("process_scan", exc)
            continue

        for fd in descriptors:
            try:
                target = fd.readlink()
            except PermissionError:
                permission_errors += 1
                continue
            except OSError as exc:
                other_errors += 1
                record_error("fd_readlink", exc)
                continue

            if target.parent == Path("/dev/dri"):
                if not re.fullmatch(r"(renderD|card)\d+", target.name):
                    continue

                drm.add(target.name)
                vendor = _drm_vendor(target.name)

                if vendor == "0x10de":
                    nvidia.add(target.name)
                elif vendor is None:
                    unknown_vendors += 1

            elif re.fullmatch(
                r"/dev/nvidia(?:\d+|ctl|-uvm|-uvm-tools|-modeset)",
                str(target),
            ):
                nvidia.add(target.name)

    complete = (
        processes > 0
        and permission_errors == 0
        and other_errors == 0
        and unknown_vendors == 0
    )

    status = "OBSERVED" if complete else "PARTIAL"

    if processes == 0:
        status = "UNKNOWN"

    return {
        "status": status,
        "process_count": processes,
        "permission_errors": permission_errors,
        "other_errors": other_errors,
        "error_counts": error_counts,
        "unknown_vendor_count": unknown_vendors,
        "drm_access": sorted(drm),
        "nvidia_access": sorted(nvidia),
        "nvidia_device_access_detected": (
            True if nvidia else False if complete else None
        ),
        "reason": (None if complete else "process_or_device_observation_incomplete"),
    }


def _observe_vr_devices_with_retry(uid: int) -> Result:
    """Retain incomplete observations; never retry away a positive finding."""
    attempts: list[Result] = []
    for index in range(3):
        result = _observe_vr_devices(uid)
        attempts.append(result)
        if (
            result["nvidia_device_access_detected"] is True
            or result["status"] == "OBSERVED"
            or result["permission_errors"] != 0
            or result["unknown_vendor_count"] != 0
        ):
            break
        if index < 2:
            time.sleep(0.25)
    return {**attempts[-1], "observation_attempts": attempts}


def _observe_vr_drm_access(uid: int) -> list[str]:
    result = _observe_vr_devices(uid)
    values = result.get("drm_access")
    return [str(value) for value in values] if isinstance(values, list) else []


def _observe_vr_nvidia_access(uid: int) -> list[str]:
    result = _observe_vr_devices(uid)
    values = result.get("nvidia_access")
    return [str(value) for value in values] if isinstance(values, list) else []


def _check_maps_library(pid_dir: Path, library_path: str) -> bool:
    """Verify a library is mapped in /proc/PID/maps (read-only check)."""
    maps_file = pid_dir / "maps"
    try:
        content = maps_file.read_text()
        lib_name = Path(library_path).name
        return lib_name in content
    except OSError:
        return False


def _gpu() -> Result:
    try:
        devices = discover_gpus()
    except OSError:
        return {
            "status": "UNKNOWN",
            "reason": "GPU discovery failed: OSError during sysfs scan",
            "devices": [],
        }
    return {
        "status": "OBSERVED",
        "devices": [
            {
                "pci": g.pci,
                "vendor": g.vendor,
                "role": g.role,
                "drm_card": _resolve_pci_drm(g.pci),
            }
            for g in devices
        ],
        "active_gpu_separation_verified": False,
    }


def _displays() -> Result:
    output = _command("displays")
    if output is None:
        return {
            "status": "UNKNOWN",
            "reason": "kscreen-doctor unavailable or returned non-zero",
            "displays": [],
        }
    screens: list[Result] = []
    for line in output.splitlines():
        match = re.match(r"^Output:\s+\d+\s+([A-Za-z0-9_.-]+)", line)
        if match:
            screens.append({"name": match[1], "enabled": False, "connected": False})
        elif screens:
            value = line.strip()
            if value in ("enabled", "connected"):
                screens[-1][value] = True
            elif value.startswith("Modes:"):
                mode_match = re.search(r"(\d+x\d+)@(\d+(?:\.\d+)?)\*", value)
                if mode_match:
                    screens[-1]["resolution"] = mode_match[1]
                    screens[-1]["hz"] = mode_match[2]
                    screens[-1]["mode"] = f"{mode_match[1]}@{mode_match[2]}"
            elif value.startswith("Scale:"):
                screens[-1]["scale"] = value.split(":", 1)[1].strip()
            elif value.lower().startswith("priority"):
                screens[-1]["priority"] = value.split(None, 1)[1].strip()
            elif value.startswith("Geometry:"):
                screens[-1]["geometry"] = value.split(":", 1)[1].strip()
    for s in screens:
        s.setdefault("scale", None)
        s.setdefault("priority", None)
        s.setdefault("geometry", None)
    if screens:
        return {"status": "OBSERVED", "displays": screens}
    return {
        "status": "UNKNOWN",
        "reason": "no outputs detected by kscreen-doctor",
        "displays": [],
    }


def _session() -> Result:
    uid = os.getuid()
    names: set[str] = set()
    vr_pids: list[Path] = []
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            if path.stat().st_uid == uid:
                comm = path.read_text().strip().lower()
                names.add(comm)
                if _is_vr_process(comm):
                    vr_pids.append(path.parent)
        except OSError:
            continue

    dbus_namehasowner_output = _command("dbus_namehasowner")
    dbus_name_seen: bool | None = None
    dbus_owner_present: bool | None = None
    if dbus_namehasowner_output is not None:
        raw = dbus_namehasowner_output.strip()
        if raw == "b true":
            dbus_name_seen = True
            dbus_owner_present = True
        elif raw == "b false":
            dbus_name_seen = False
            dbus_owner_present = False
        else:
            dbus_name_seen = None
            dbus_owner_present = None

    wivrn_flatpak_version: str | None = None
    flatpak_output = _command("flatpak_info")
    if flatpak_output is not None:
        for line in flatpak_output.splitlines():
            if line.strip().startswith("Version:"):
                wivrn_flatpak_version = line.strip().split(":", 1)[1].strip()
                break

    flatpak_running: bool | None = None
    flatpak_ps_output = _command("flatpak_ps")
    if flatpak_ps_output is not None:
        flatpak_running = "io.github.wivrn.wivrn" in flatpak_ps_output

    gpu_observation = _observe_vr_devices_with_retry(uid)
    drm_access = gpu_observation["drm_access"]
    nvidia_access = gpu_observation["nvidia_access"]

    return {
        "status": "OBSERVED",
        "wivrn_process_seen": any(n.startswith("wivrn") for n in names),
        "wayvr_process_seen": any(
            n.startswith("wayvr") or n == "apprun" for n in names
        ),
        "dbus_name_seen": dbus_name_seen,
        "dbus_owner_present": dbus_owner_present,
        "wivrn_flatpak_version": wivrn_flatpak_version,
        "flatpak_running": flatpak_running,
        "drm_access": drm_access,
        "nvidia_access": nvidia_access,
        "gpu_observation": gpu_observation,
        "headset_connected": None,
        "session_running": None,
    }


def _health() -> Result:
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    sock = runtime / "wivrn/comp_ipc"
    try:
        present = stat.S_ISSOCK(sock.lstat().st_mode)
    except OSError:
        present = False

    listeners = _command("ipc")
    listening: bool | None = None
    if listeners is not None:
        listening = any(
            "LISTEN" in line.split() and str(sock) in line.split()
            for line in listeners.splitlines()
        )

    manifest = Path.home() / ".config/openxr/1/active_runtime.json"
    valid = False
    library_path: str | None = None
    manifest_dir: Path | None = None
    try:
        resolved_manifest = manifest.resolve(strict=True)
        manifest_dir = resolved_manifest.parent
        data = json.loads(resolved_manifest.read_text())
        raw_lib_path = data["runtime"]["library_path"]
        if not isinstance(raw_lib_path, str) or not raw_lib_path:
            raise ValueError("empty library_path")
        if os.path.isabs(raw_lib_path):
            library_path = raw_lib_path
        else:
            library_path = str(manifest_dir / raw_lib_path)
        valid = True
    except (OSError, ValueError, KeyError, TypeError):
        pass

    library_exists = False
    if library_path:
        library_exists = Path(library_path).is_file()

    library_maps_readonly: bool | None = None
    if library_path and library_exists:
        for pid_dir in Path("/proc").glob("[0-9]*"):
            try:
                pid_dir.stat()
            except OSError:
                continue
            if _check_maps_library(pid_dir, library_path):
                library_maps_readonly = True
                break
        else:
            library_maps_readonly = False

    return {
        "status": "OBSERVED",
        "ipc_socket": present,
        "ipc_listening": listening,
        "runtime_manifest_parsed": valid,
        "runtime_library_path": library_path,
        "runtime_library_exists": library_exists,
        "runtime_library_maps_readonly": library_maps_readonly,
        "runtime_load_verified": False,
        "hardware_verified": False,
    }


def _audit_path(*, create: bool = False) -> Path:
    root = Path.home() / ".local/state/vr-platform-audit-v2"
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise PermissionError("unsafe audit directory")
    return root / "events.jsonl"


def _audit(section: str, run_id: str) -> None:
    """Structured audit log: only run_id, section, time.
    No raw stdout/stderr or credentials are logged."""
    event = {
        "run_id": run_id,
        "section": section,
        "time": datetime.now(UTC).isoformat(),
    }
    fd = os.open(
        _audit_path(create=True),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
        0o600,
    )
    with os.fdopen(fd, "a") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise PermissionError("unsafe audit file")
        stream.write(json.dumps(event) + "\n")


def collect(section: str, *, record: bool = False) -> Result:
    if section not in SECTIONS:
        raise ValueError("unknown section")
    probes = {
        "gpu": _gpu,
        "displays": _displays,
        "health": _health,
        "session": _session,
    }
    run_id = uuid.uuid4().hex
    result: Result = {"run_id": run_id, "mode": "READ_ONLY", "hardware_verified": False}
    if section in ("doctor", "diagnostics"):
        result.update({key: fn() for key, fn in probes.items()})
    elif section == "audit":
        result["status"] = "LOCAL_METADATA_ONLY"
        try:
            path = _audit_path()
            info = path.lstat()
            result["audit_file_present"] = stat.S_ISREG(info.st_mode)
        except OSError:
            result["audit_file_present"] = False
    else:
        result.update(probes[section]())
    if record and section != "audit":
        try:
            _audit(section, run_id)
            result["audit_recorded"] = True
        except OSError:
            result["audit_recorded"] = False
    return result

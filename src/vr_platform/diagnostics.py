"""Read-only Linux diagnostics; results are observations, not E2E proof."""

import json
import os
import re
import stat
import subprocess  # nosec B404
import uuid
from datetime import UTC, datetime
from pathlib import Path

from vr_platform.safety import discover_gpus

Result = dict[str, object]
SECTIONS = ("doctor", "gpu", "displays", "health", "session", "diagnostics", "audit")


def _command(name: str) -> str | None:
    commands = {
        "displays": ("/usr/bin/kscreen-doctor", "-o"),
        "ipc": ("/usr/bin/ss", "-xlH"),
        "dbus": ("/usr/bin/busctl", "--user", "list", "--no-pager"),
    }
    if name not in commands:
        raise ValueError("unknown probe")
    try:
        result = subprocess.run(  # nosec B603
            commands[name],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _gpu() -> Result:
    try:
        devices = discover_gpus()
    except OSError:
        return {"status": "UNKNOWN", "devices": []}
    return {
        "status": "OBSERVED",
        "devices": [
            {"pci": g.pci, "vendor": g.vendor, "role": g.role} for g in devices
        ],
        "active_gpu_separation_verified": False,
    }


def _displays() -> Result:
    output = _command("displays")
    if output is None:
        return {"status": "UNKNOWN", "displays": []}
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
                mode = re.search(r"(\d+x\d+@\d+(?:\.\d+)?)\*", value)
                if mode:
                    screens[-1]["mode"] = mode[1]
    return {"status": "OBSERVED" if screens else "UNKNOWN", "displays": screens}


def _session() -> Result:
    names: set[str] = set()
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            if path.stat().st_uid == os.getuid():
                names.add(path.read_text().strip().lower())
        except OSError:
            continue
    dbus = _command("dbus")
    return {
        "status": "OBSERVED",
        "wivrn_process_seen": "wivrn-server" in names,
        "wayvr_process_seen": any(n.startswith("wayvr") for n in names),
        "dbus_name_seen": None
        if dbus is None
        else any(
            line.split()[:1] == ["io.github.wivrn.Server"] for line in dbus.splitlines()
        ),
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
    listening = (
        None
        if listeners is None
        else any(
            "LISTEN" in line.split() and str(sock) in line.split()
            for line in listeners.splitlines()
        )
    )
    manifest = Path.home() / ".config/openxr/1/active_runtime.json"
    valid = False
    try:
        data = json.loads(manifest.read_text())
        library = data["runtime"]["library_path"]
        valid = isinstance(library, str) and bool(library)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {
        "status": "OBSERVED",
        "ipc_socket": present,
        "ipc_listening": listening,
        "runtime_manifest_parsed": valid,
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

import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

out = Path(__file__).resolve().parent
binary = out / "vr-native-display"

clients = {}
results = []
capture_results = []

specs = [
    (1, 1280, 720, 1.0),
    (2, 1920, 1080, 1.0),
    (3, 2560, 1440, 1.0),
    (4, 1920, 1080, 2.0),
    (5, 1920, 1080, 1.0),
    (6, 1920, 1080, 1.0),
]

run_tag = f"dynamic-{os.getpid()}"
sequence = 0


def snapshot(label):
    raw = subprocess.check_output(
        ["kscreen-doctor", "-j"],
        text=True,
        timeout=15,
    )

    (out / f"{label}.json").write_text(raw)

    rows = [
        r for r in json.loads(raw)["outputs"]
        if r.get("enabled") and r.get("connected")
    ]

    mapped = {r["id"]: r for r in rows}

    assert len(mapped) == len(rows)

    return mapped


def signature(row):
    return {
        key: row.get(key)
        for key in (
            "id", "name", "uuid", "pos", "scale",
            "size", "rotation", "priority",
        )
    } | {
        "mode": [
            (m["size"], m["refreshRate"])
            for m in row["modes"]
            if m["id"] == row["currentModeId"]
        ]
    }


baseline = snapshot("baseline")

assert len(baseline) == 2

assert {r["name"] for r in baseline.values()} == {
    "HDMI-A-1",
    "DP-1",
}

physical = {
    k: signature(v)
    for k, v in baseline.items()
}


def verify_physical(rows):
    for key, sig in physical.items():
        assert key in rows
        assert signature(rows[key]) == sig, (
            "PHYSICAL_DISPLAY_CHANGED"
        )



def reconcile_output_identity(client, row, physical_ids):
    assert row["name"] == client["name"]

    assert row["id"] not in physical_ids

    if client.get("uuid") is not None:
        assert row.get("uuid") == client["uuid"]

    assert row["scale"] == client["scale"]
    assert row["size"] == client["size"]

    old_id = client["output_id"]
    new_id = row["id"]

    assert isinstance(new_id, int)
    assert new_id > 0

    return old_id, new_id


def pipewire_objects():
    raw = subprocess.check_output(
        ["pw-dump"],
        text=True,
        timeout=15,
    )

    return json.loads(raw)


def pipewire_serial(node, objects):
    matches = [
        obj for obj in objects
        if obj.get("id") == node
        and obj.get("type") == "PipeWire:Interface:Node"
    ]

    assert len(matches) == 1, (
        f"PIPEWIRE_NODE_NOT_FOUND node={node}"
    )

    props = matches[0].get("info", {}).get("props", {})

    serial = props.get("object.serial")

    assert serial is not None

    return str(serial)


def verify_pipewire_identity():
    objects = pipewire_objects()

    for client in clients.values():
        assert pipewire_serial(
            client["node"], objects
        ) == client["serial"], (
            "PIPEWIRE_OBJECT_SERIAL_CHANGED"
        )


def verify_live(label):
    rows = snapshot(label)

    verify_physical(rows)

    expected = {
        c["name"] for c in clients.values()
    }

    actual = {
        row["name"]
        for key, row in rows.items()
        if key not in physical
    }

    assert expected == actual, (
        f"VIRTUAL_SET_MISMATCH "
        f"expected={expected} actual={actual}"
    )

    assert len(rows) == 2 + len(clients)

    for client in clients.values():
        proc = client["proc"]

        assert proc.poll() is None, (
            "UNEXPECTED_NATIVE_CLIENT_EXIT"
        )

        match = [
            row for row in rows.values()
            if row["name"] == client["name"]
        ]

        assert len(match) == 1

        row = match[0]


        old_id, new_id = reconcile_output_identity(
            client,
            row,
            set(physical),
        )

        if old_id != new_id:
            print(
                "OUTPUT_ID_REBOUND",
                f"name={client['name']}",
                f"old={old_id}",
                f"new={new_id}",
                flush=True,
            )

        client["output_id"] = new_id

        if client["uuid"] is not None:
            assert row.get("uuid") == client["uuid"]

        assert row["scale"] == client["scale"]
        assert row["size"] == client["size"]

        modes = [
            m for m in row["modes"]
            if m["id"] == row["currentModeId"]
        ]

        assert len(modes) == 1
        assert modes[0]["size"] == client["size"]

    verify_pipewire_identity()

    return rows


def stop_process(proc):
    if proc.poll() is None:
        proc.terminate()

        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    return proc.returncode



def generation_parameters(width, height, scale, strategy):
    if scale == 1.0:
        return width, height, scale

    if strategy == "CREATE_PIXEL_SIZE_THEN_KSCREEN_SCALE":
        return (
            round(width * scale),
            round(height * scale),
            1.0,
        )

    if strategy == "NATIVE_PIXEL_SIZE_THEN_KSCREEN_SCALE":
        return width, height, scale

    raise RuntimeError("UNSUPPORTED_SCALE_STRATEGY")


def enforce_output_scale(row, name, expected_size, scale):
    output_id = row["id"]

    assert output_id not in physical
    assert row["name"] == name
    assert name.startswith("Virtual-vrp-")

    for attempt in range(10):
        rows = snapshot(
            f"scale-{sequence}-settle-{attempt}"
        )

        verify_physical(rows)

        assert output_id in rows

        row = rows[output_id]

        assert row["name"] == name

        assert row["size"] == expected_size, (
            f"PIXEL_SIZE_MISMATCH "
            f"expected={expected_size} "
            f"actual={row['size']}"
        )

        if abs(row["scale"] - scale) < 0.001:
            print(
                "SCALE_VERIFIED",
                f"output_id={output_id}",
                f"scale={row['scale']}",
                flush=True,
            )
            return row

        if attempt == 2:
            command = [
                "kscreen-doctor",
                f"output.{output_id}.scale.{scale}",
            ]

            (out / f"scale-{sequence}-command.json").write_text(
                json.dumps(command, indent=2)
            )

            subprocess.run(
                command,
                check=True,
                timeout=15,
            )

            print(
                "KSCREEN_SCALE_REQUESTED",
                f"output_id={output_id}",
                f"scale={scale}",
                flush=True,
            )

        time.sleep(0.5)

    raise RuntimeError(
        f"SCALE_NOT_APPLIED "
        f"expected={scale} "
        f"actual={row['scale']}"
    )


def create_display(spec):
    global sequence

    index, width, height, scale = spec

    strategy = json.loads(
        (out / "scale-rootcause.json").read_text()
    )["strategy"]

    gen_width, gen_height, gen_scale = generation_parameters(
        width, height, scale, strategy
    )


    assert index not in clients
    assert len(clients) < 6

    sequence += 1

    tag = f"{run_tag}-{index}-{sequence}"
    name = f"Virtual-vrp-{tag}-1"

    before = verify_live(
        f"before-create-{sequence}"
    )

    log = out / f"client-{sequence}.log"

    with log.open("w") as fp:
        proc = subprocess.Popen(
            [
                str(binary),
                "1",
                tag,
                str(gen_width),
                str(gen_height),
                str(gen_scale),
            ],
            stdout=fp,
            stderr=subprocess.STDOUT,
        )

    registered = False

    try:
        deadline = time.monotonic() + 25

        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(
                    "NATIVE_CREATE_FAILED"
                )

            text = log.read_text()

            if "ALL_STREAMS_READY count=1" in text:
                break

            time.sleep(0.25)

        else:
            raise TimeoutError("NATIVE_CREATE_TIMEOUT")

        nodes = re.findall(
            r"STREAM_CREATED index=1 node=(\d+)",
            text,
        )

        assert len(nodes) == 1

        node = int(nodes[0])

        assert node > 0

        assert node not in {
            c["node"] for c in clients.values()
        }

        for attempt in range(15):
            rows = snapshot(
                f"create-{sequence}-{attempt}"
            )

            verify_physical(rows)

            matches = [
                r for r in rows.values()
                if r["name"] == name
            ]

            if len(matches) == 1:
                row = matches[0]
                break

            time.sleep(0.5)

        else:
            raise RuntimeError("NEW_OUTPUT_NOT_FOUND")

        assert row["id"] not in physical

        assert name not in {
            r["name"] for r in before.values()
        }

        assert len(rows) == len(before) + 1

        expected_size = {
            "width": round(width * scale),
            "height": round(height * scale),
        }

        print(
            "OBSERVED_OUTPUT",
            f"index={index}",
            f"size={row['size']}",
            f"scale={row['scale']}",
            flush=True,
        )

        row = enforce_output_scale(
            row,
            name,
            expected_size,
            scale,
        )

        assert abs(row["scale"] - scale) < 0.001

        assert row["size"] == expected_size, (
            f"RESOLUTION_MISMATCH "
            f"expected={expected_size} "
            f"actual={row['size']}"
        )

        serial = pipewire_serial(
            node,
            pipewire_objects(),
        )

        clients[index] = {
            "proc": proc,
            "index": index,
            "name": name,
            "node": node,
            "serial": serial,
            "output_id": row["id"],
            "uuid": row.get("uuid"),
            "width": width,
            "height": height,
            "scale": scale,
            "size": row["size"],
        }

        registered = True

        verify_live(
            f"create-{sequence}-verified"
        )

        record = {
            key: value
            for key, value in clients[index].items()
            if key != "proc"
        }

        results.append({
            "operation": "CREATE",
            "status": "VERIFIED",
            **record,
        })

        print(
            "CREATE_PASS",
            f"index={index}",
            f"node={node}",
            f"size={row['size']}",
            f"scale={scale}",
            flush=True,
        )

    finally:
        if not registered:
            stop_process(proc)


def remove_display(index):
    global sequence

    sequence += 1

    client = clients[index]

    verify_live(f"before-remove-{sequence}")

    rc = stop_process(client["proc"])

    assert rc == 0

    del clients[index]

    for attempt in range(15):
        rows = snapshot(
            f"remove-{sequence}-{attempt}"
        )

        verify_physical(rows)

        if not any(
            row["name"] == client["name"]
            for row in rows.values()
        ):
            break

        time.sleep(0.5)

    else:
        raise RuntimeError("OUTPUT_NOT_REMOVED")

    verify_live(f"remove-{sequence}-verified")

    for attempt in range(10):
        objects = pipewire_objects()

        serials = {
            str(
                obj.get("info", {})
                   .get("props", {})
                   .get("object.serial")
            )
            for obj in objects
            if obj.get("type") == "PipeWire:Interface:Node"
        }

        if client["serial"] not in serials:
            break

        time.sleep(0.5)

    else:
        raise RuntimeError("REMOVED_PIPEWIRE_NODE_STILL_PRESENT")

    print(
        "REMOVED_PIPEWIRE_SERIAL_ABSENT=PASS",
        flush=True,
    )


    results.append({
        "operation": "REMOVE",
        "index": index,
        "status": "VERIFIED",
        "remaining": len(clients),
    })

    print(
        "REMOVE_PASS",
        f"index={index}",
        f"remaining={len(clients)}",
        flush=True,
    )


def run_capture_attempt(index, client, animated):
    variant = "animated" if animated else "static"
    node = client["node"]
    serial = client["serial"]

    assert pipewire_serial(
        node,
        pipewire_objects(),
    ) == serial

    pattern = None
    pattern_fp = None
    result = None
    timed_out = False

    log = out / f"capture-{index}-{variant}.log"

    started = time.monotonic()

    try:
        if animated:
            pattern_log = (
                out / f"pattern-{index}.log"
            )

            pattern_fp = pattern_log.open("w")

            pattern = subprocess.Popen(
                [
                    "/usr/bin/python3",
                    str(out / "pattern.py"),
                    client["name"],
                ],
                stdout=pattern_fp,
                stderr=subprocess.STDOUT,
                env=os.environ | {
                    "QT_QPA_PLATFORM": "wayland",
                    "QT_QUICK_BACKEND": "software",
                },
            )

            deadline = time.monotonic() + 8

            while time.monotonic() < deadline:
                if pattern.poll() is not None:
                    raise RuntimeError(
                        "PATTERN_PROCESS_EXITED"
                    )

                if '"status": "PATTERN_READY"' in (
                    pattern_log.read_text()
                ):
                    break

                time.sleep(0.2)

            else:
                raise TimeoutError(
                    "PATTERN_READY_TIMEOUT"
                )

        command = [
            "gst-launch-1.0",
            "-v",
            "pipewiresrc",
            f"target-object={serial}",
            "keepalive-time=0",
            "resend-last=false",
            "num-buffers=30",
            "!",
            "video/x-raw",
            "!",
            "identity",
            "silent=false",
            "!",
            "fakesink",
            "sync=false",
        ]

        started = time.monotonic()

        with log.open("w") as fp:
            try:
                result = subprocess.run(
                    command,
                    stdout=fp,
                    stderr=subprocess.STDOUT,
                    timeout=20 if animated else 8,
                    env=os.environ | {
                        "LC_ALL": "C.UTF-8"
                    },
                )

            except subprocess.TimeoutExpired:
                timed_out = True

        elapsed = time.monotonic() - started

    finally:
        if pattern is not None:
            stop_process(pattern)

        if pattern_fp is not None:
            pattern_fp.close()

    text = log.read_text(errors="replace")

    events = re.findall(
        r"last-message\s*=\s*chain.*?"
        r"\((\d+) bytes,.*?"
        r"pts:\s*([^,]+),",
        text,
    )

    expected_size = client["size"]

    caps_match = re.search(
        r"GstPipeWireSrc:.*?caps = "
        r"video/x-raw,.*?"
        r"format=\(string\)(\w+),.*?"
        r"width=\(int\)(\d+),\s*"
        r"height=\(int\)(\d+)",
        text,
    )

    negotiated = None

    if caps_match:
        fmt, width, height = caps_match.groups()

        negotiated = {
            "format": fmt,
            "width": int(width),
            "height": int(height),
        }

    resolution_ok = bool(
        negotiated
        and negotiated["width"] == expected_size["width"]
        and negotiated["height"] == expected_size["height"]
    )

    positive_buffers = sum(
        int(size) > 0
        for size, pts in events
    )

    unique_pts = len({
        pts.strip()
        for size, pts in events
        if int(size) > 0
        and pts.strip() not in {
            "none",
            "99:99:99.999999999",
        }
    })

    eos = "Got EOS" in text

    passed = (
        result is not None
        and result.returncode == 0
        and not timed_out
        and eos
        and resolution_ok
        and positive_buffers >= 30
        and unique_pts >= 25
    )

    report = {
        "index": index,
        "node": node,
        "serial": serial,
        "variant": variant,
        "returncode": (
            result.returncode if result else None
        ),
        "timed_out": timed_out,
        "elapsed_seconds": elapsed,
        "requested_buffers": 30,
        "observed_buffer_events": len(events),
        "positive_buffers": positive_buffers,
        "unique_pts": unique_pts,
        "negotiated": negotiated,
        "resolution_ok": resolution_ok,
        "eos_observed": eos,
        "content_saved": False,
        "status": (
            "VERIFIED" if passed
            else "PARTIALLY_VERIFIED"
        ),
    }

    print(json.dumps(report), flush=True)

    return report


def capture_node(index):
    verify_live(f"capture-{index}-before")

    client = clients[index]

    attempts = []

    # 静止画面と動的画面を区別して記録する。
    if index == 2:
        attempts.append(
            run_capture_attempt(
                index, client, False
            )
        )

    for attempt in range(2):
        try:
            report = run_capture_attempt(
                index, client, True
            )

        except (
            RuntimeError,
            TimeoutError,
            subprocess.TimeoutExpired,
        ) as exc:
            report = {
                "index": index,
                "status": "FAILED",
                "variant": "animated",
                "error": repr(exc),
                "content_saved": False,
            }

        report["attempt"] = attempt + 1

        attempts.append(report)

        verify_live(
            f"capture-{index}-after-{attempt}"
        )

        if report["status"] == "VERIFIED":
            break

    final = {
        "index": index,
        "status": (
            "VERIFIED"
            if any(
                r.get("status") == "VERIFIED"
                and r.get("variant") == "animated"
                for r in attempts
            )
            else "PARTIALLY_VERIFIED"
        ),
        "attempts": attempts,
    }

    capture_results.append(final)

    print(
        "CAPTURE_FINAL",
        json.dumps(final),
        flush=True,
    )

    return final["status"] == "VERIFIED"


def percentile(values, q):
    if not values:
        return None

    values = sorted(values)

    pos = (len(values) - 1) * q

    lo = int(pos)
    hi = min(lo + 1, len(values) - 1)

    return values[lo] + (
        values[hi] - values[lo]
    ) * (pos - lo)


def pts_seconds(value):
    try:
        parts = value.strip().split(":")

        if len(parts) != 3:
            return None

        h, m, s = map(float, parts)

        if h >= 24:
            return None

        return h * 3600 + m * 60 + s

    except ValueError:
        return None


def gpu_sample():
    result = {}

    for card in Path("/sys/class/drm").glob("card[0-9]*"):
        device = card / "device"

        try:
            vendor = (
                device / "vendor"
            ).read_text().strip()

            if vendor != "0x1002":
                continue

            row = {
                "card": card.name,
                "vendor": vendor,
            }

            for name in (
                "gpu_busy_percent",
                "mem_busy_percent",
                "mem_info_vram_used",
                "mem_info_vram_total",
            ):
                path = device / name

                try:
                    row[name] = int(
                        path.read_text().strip()
                    )
                except (OSError, ValueError):
                    row[name] = None

            result[card.name] = row

        except OSError:
            continue

    return result



def adaptive_interval(index, foreground, fg_ms, bg_ms):
    assert index in range(1, 7)
    assert foreground in range(1, 7)
    assert fg_ms in {16, 33}
    assert bg_ms in {33, 100, 200}

    return fg_ms if index == foreground else bg_ms


def concurrent_capture(count, duration):
    import threading

    stage = os.environ.get(
        "VRP_BENCHMARK_STAGE",
        f"parallel-{count}",
    )

    selected = sorted(clients)[:count]

    verify_live(f"{stage}-before")

    patterns = {}
    captures = {}
    handles = []
    readers = []
    events = {}
    caps = {}
    reader_errors = []

    metrics = {
        "stage": stage,
        "count": count,
        "duration_seconds": duration,
        "screens": [],
        "gpu_samples": [],
        "status": "FAILED",
        "content_saved": False,
    }

    def read_capture(index, proc, fp):
        try:
            for line in proc.stdout:
                now = time.monotonic()

                fp.write(line)

                if "GstPipeWireSrc:" in line:
                    if "caps = video/x-raw" in line:
                        caps[index] = line.strip()

                match = re.search(
                    r"last-message\s*=\s*chain.*?"
                    r"\((\d+) bytes,.*?"
                    r"pts:\s*([^,]+),",
                    line,
                )

                if match:
                    size, pts = match.groups()

                    events[index].append({
                        "arrival": now,
                        "bytes": int(size),
                        "pts": pts_seconds(pts),
                    })

        except Exception as exc:
            reader_errors.append(
                (index, repr(exc))
            )

        finally:
            fp.flush()

    def stop_capture(proc):
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)

            try:
                proc.wait(timeout=5)

            except subprocess.TimeoutExpired:
                stop_process(proc)

        return proc.returncode

    try:
        print(
            "PARALLEL_BEGIN",
            f"count={count}",
            f"duration={duration}",
            flush=True,
        )

        for index in selected:
            client = clients[index]

            path = out / (
                f"{stage}-pattern-{index}.log"
            )

            fp = path.open("w")
            handles.append(fp)

            proc = subprocess.Popen(
                [
                    "/usr/bin/python3",
                    str(out / "pattern.py"),
                    client["name"],
                ],
                stdout=fp,
                stderr=subprocess.STDOUT,
                env=os.environ | {
                    "QT_QPA_PLATFORM": "wayland",
                    "QT_QUICK_BACKEND": "software",
                    "VRP_DAMAGE_MODE": "small",
                    "VRP_INTERVAL_MS": str(
                        adaptive_interval(
                            index,
                            int(os.environ["VRP_FOREGROUND"]),
                            int(os.environ["VRP_FG_MS"]),
                            int(os.environ["VRP_BG_MS"]),
                        )
                    ),
                },
            )

            patterns[index] = (proc, path)

        deadline = time.monotonic() + 15

        while time.monotonic() < deadline:
            assert all(
                p.poll() is None
                for p, path in patterns.values()
            ), "PATTERN_PROCESS_EXITED"

            if all(
                '"status": "PATTERN_READY"'
                in path.read_text()
                for p, path in patterns.values()
            ):
                break

            time.sleep(0.2)

        else:
            raise TimeoutError("PATTERN_READY_TIMEOUT")

        for index in selected:
            client = clients[index]

            assert pipewire_serial(
                client["node"],
                pipewire_objects(),
            ) == client["serial"]

            command = [
                "gst-launch-1.0",
                "-e",
                "-v",
                "pipewiresrc",
                f"target-object={client['serial']}",
                "keepalive-time=0",
                "resend-last=false",
                "!",
                "video/x-raw",
                "!",
                "identity",
                "silent=false",
                "!",
                "fakesink",
                "sync=false",
            ]

            fp = (
                out / f"{stage}-capture-{index}.log"
            ).open("w")

            handles.append(fp)

            events[index] = []

            proc = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=os.environ | {
                    "LC_ALL": "C.UTF-8"
                },
            )

            captures[index] = proc

            reader = threading.Thread(
                target=read_capture,
                args=(index, proc, fp),
                daemon=True,
            )

            readers.append(reader)

            reader.start()

        # 全ストリームがバッファを供給するまで待機。
        deadline = time.monotonic() + 20

        while time.monotonic() < deadline:
            assert all(
                p.poll() is None
                for p in captures.values()
            ), "CAPTURE_PROCESS_EXITED"

            if all(
                len(events[i]) >= 3
                for i in selected
            ):
                break

            time.sleep(0.2)

        else:
            raise TimeoutError(
                "ALL_STREAMS_NOT_READY"
            )

        # 全画面に共通する観測時間を使用。
        start = time.monotonic()
        end = start + duration

        sample = 0

        print(
            f"PARALLEL_MEASUREMENT_BEGIN={count}",
            flush=True,
        )

        while time.monotonic() < end:

            assert not reader_errors, reader_errors

            assert all(
                p.poll() is None
                for p in captures.values()
            ), "CAPTURE_PROCESS_EXITED"

            assert all(
                p.poll() is None
                for p, path in patterns.values()
            ), "PATTERN_PROCESS_EXITED"

            verify_live(
                f"{stage}-hold-{sample}"
            )

            metrics["gpu_samples"].append({
                "elapsed_seconds":
                    time.monotonic() - start,
                "amd": gpu_sample(),
            })

            print(
                "PARALLEL_HOLD",
                f"count={count}",
                f"elapsed={time.monotonic()-start:.1f}",
                {
                    i: len(events[i])
                    for i in selected
                },
                flush=True,
            )

            sample += 1

            time.sleep(
                min(
                    2,
                    max(0, end - time.monotonic()),
                )
            )

        for proc in captures.values():
            stop_capture(proc)

        for reader in readers:
            reader.join(timeout=5)

        assert not any(
            reader.is_alive()
            for reader in readers
        ), "CAPTURE_READER_NOT_STOPPED"

        assert not reader_errors, reader_errors

        for index in selected:
            window = [
                event
                for event in events[index]
                if start <= event["arrival"] < end
                and event["bytes"] > 0
            ]

            pts = [
                event["pts"]
                for event in window
                if event["pts"] is not None
            ]

            gaps = [
                (b - a) * 1000
                for a, b in zip(pts, pts[1:])
                if b > a
            ]

            unique = len(set(pts))

            rate = len(window) / duration

            caps_text = caps.get(index, "")

            client = clients[index]

            width_match = re.search(
                r"width=\(int\)(\d+)",
                caps_text,
            )

            height_match = re.search(
                r"height=\(int\)(\d+)",
                caps_text,
            )

            resolution_ok = bool(
                width_match
                and height_match
                and int(width_match.group(1))
                    == client["size"]["width"]
                and int(height_match.group(1))
                    == client["size"]["height"]
            )

            # 1秒単位で全観測区間の供給状態を確認。
            buckets = [0] * duration

            for event in window:
                slot = int(
                    event["arrival"] - start
                )

                if 0 <= slot < duration:
                    buckets[slot] += 1

            row = {
                "index": index,
                "node": client["node"],
                "serial": client["serial"],
                "size": client["size"],
                "resolution_ok": resolution_ok,
                "buffers": len(window),
                "unique_pts": unique,
                "duplicate_pts": len(pts) - unique,
                "missing_pts": len(window) - len(pts),
                "receive_rate": rate,
                "pts_gap_p50_ms":
                    percentile(gaps, 0.50),
                "pts_gap_p95_ms":
                    percentile(gaps, 0.95),
                "pts_gap_max_ms":
                    max(gaps) if gaps else None,
                "buffers_per_second": buckets,
                "empty_seconds": buckets.count(0),
                "capture_exit_code":
                    captures[index].returncode,
                "caps": caps_text,
            }

            # 初期の同時キャプチャ受入基準。
            row["passed"] = (
                resolution_ok
                and len(window) >= 30
                and unique >= 25
                and row["empty_seconds"] == 0
                and captures[index].returncode == 0
            )

            metrics["screens"].append(row)

            print(
                "PARALLEL_METRIC",
                json.dumps(row),
                flush=True,
            )

        metrics["status"] = (
            "VERIFIED"
            if len(metrics["screens"]) == count
            and all(
                r["passed"]
                for r in metrics["screens"]
            )
            else "PARTIALLY_VERIFIED"
        )

    finally:
        for proc in captures.values():
            stop_capture(proc)

        for reader in readers:
            reader.join(timeout=5)

        for proc, path in patterns.values():
            stop_process(proc)

        for fp in handles:
            fp.close()

        (
            out / f"{stage}-metrics.json"
        ).write_text(
            json.dumps(metrics, indent=2)
        )

    verify_live(f"{stage}-after")

    print(
        "PARALLEL_RESULT",
        f"count={count}",
        metrics["status"],
        flush=True,
    )

    return metrics


def interrupted(sig, frame):
    raise SystemExit(128 + sig)


signal.signal(signal.SIGTERM, interrupted)

restored = False
dynamic_pass = False
resolution_pass = False
capture_pass = False

try:
    print("=== MIXED RESOLUTION TEST ===", flush=True)

    for spec in specs:
        create_display(spec)

    verify_live("eight-outputs")

    resolution_pass = True

    print(
        "MIXED_RESOLUTION_SCALE=PASS",
        flush=True,
    )

    print("=== DYNAMIC REMOVE TEST ===", flush=True)

    survivors = {
        index: (
            client["proc"].pid,
            client["node"],
            client["serial"],
            client["name"],
        )
        for index, client in clients.items()
        if index != 3
    }

    remove_display(3)

    assert len(clients) == 5

    print("=== DYNAMIC RECREATE TEST ===", flush=True)

    create_display((3, 2560, 1440, 1.0))

    assert len(clients) == 6

    for index, before in survivors.items():
        client = clients[index]

        after = (
            client["proc"].pid,
            client["node"],
            client["serial"],
            client["name"],
        )

        assert after == before

    verify_live("dynamic-eight-outputs")

    dynamic_pass = True

    print(
        "DYNAMIC_CREATE_REMOVE_RECREATE=PASS",
        flush=True,
    )

    print("=== PIPEWIRE CAPTURE TEST ===", flush=True)

    configurations = [
        ("adaptive-a-baseline", 33, 33),
        ("adaptive-b-fg60-bg10", 16, 100),
        ("adaptive-c-fg60-bg5", 16, 200),
        ("adaptive-d-fg30-bg5", 33, 200),
        ("adaptive-e-baseline", 33, 33),
    ]

    foreground = 4

    for label, fg_ms, bg_ms in configurations:
        os.environ["VRP_BENCHMARK_STAGE"] = label
        os.environ["VRP_FOREGROUND"] = str(foreground)
        os.environ["VRP_FG_MS"] = str(fg_ms)
        os.environ["VRP_BG_MS"] = str(bg_ms)

        print(
            "ADAPTIVE_CASE",
            label,
            f"foreground={foreground}",
            f"fg_ms={fg_ms}",
            f"bg_ms={bg_ms}",
            flush=True,
        )

        result = concurrent_capture(6, 30)

        result["foreground"] = foreground
        result["foreground_interval_ms"] = fg_ms
        result["background_interval_ms"] = bg_ms
        result["damage_mode"] = "small"

        capture_results.append(result)

        (out / f"{label}-metrics.json").write_text(
            json.dumps(result, indent=2)
        )

        if result["status"] != "VERIFIED":
            break

    capture_pass = (
        len(capture_results) == 5
        and all(
            row["status"] == "VERIFIED"
            for row in capture_results
        )
    )

    print(
        "ALL_ADAPTIVE_TESTS="
        + ("PASS" if capture_pass else "PARTIAL"),
        flush=True,
    )

finally:
    for index in reversed(list(clients)):
        client = clients[index]

        rc = stop_process(client["proc"])

        results.append({
            "operation": "CLEANUP",
            "index": index,
            "returncode": rc,
        })

    clients.clear()

    try:
        for attempt in range(20):
            rows = snapshot(
                f"restore-{attempt}"
            )

            if set(rows) == set(baseline):
                verify_physical(rows)
                restored = True
                break

            time.sleep(0.5)

        assert restored

        print(
            "DYNAMIC_DISPLAY_RESTORE=PASS",
            flush=True,
        )

    finally:
        report = {
            "resolution_pass": resolution_pass,
            "dynamic_pass": dynamic_pass,
            "capture_pass": capture_pass,
            "physical_restored": restored,
            "operations": results,
            "captures": capture_results,
            "quest_rendering_verified": False,
        }

        (out / "dynamic-results.json").write_text(
            json.dumps(report, indent=2)
        )

assert resolution_pass
assert dynamic_pass
assert capture_pass
assert restored

print("ALL_DYNAMIC_STAGES=PASS", flush=True)

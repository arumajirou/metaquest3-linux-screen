"""Bounded observation retry must preserve evidence and positive findings."""

from vr_platform import diagnostics as d


def sample(status="PARTIAL", detected=None, permission=0, unknown=0):
    return {
        "status": status,
        "nvidia_device_access_detected": detected,
        "permission_errors": permission,
        "unknown_vendor_count": unknown,
        "other_errors": int(status == "PARTIAL"),
    }


def run(monkeypatch, rows):
    iterator = iter(rows)
    monkeypatch.setattr(d, "_observe_vr_devices", lambda uid: next(iterator))
    monkeypatch.setattr(d.time, "sleep", lambda seconds: None)
    return d._observe_vr_devices_with_retry(1000)


def test_recovers_and_retains_partial(monkeypatch):
    first = sample()
    last = sample("OBSERVED", False)
    result = run(monkeypatch, [first, last])
    assert result["status"] == "OBSERVED"
    assert result["observation_attempts"] == [first, last]


def test_positive_not_retried(monkeypatch):
    result = run(monkeypatch, [sample(detected=True)])
    assert result["nvidia_device_access_detected"] is True
    assert len(result["observation_attempts"]) == 1


def test_permission_not_retried(monkeypatch):
    result = run(monkeypatch, [sample(permission=1)])
    assert result["status"] == "PARTIAL"
    assert len(result["observation_attempts"]) == 1


def test_unknown_vendor_not_retried(monkeypatch):
    result = run(monkeypatch, [sample(unknown=1)])
    assert result["status"] == "PARTIAL"
    assert len(result["observation_attempts"]) == 1


def test_exhaustion_remains_incomplete(monkeypatch):
    result = run(monkeypatch, [sample(), sample(), sample()])
    assert result["nvidia_device_access_detected"] is None
    assert len(result["observation_attempts"]) == 3

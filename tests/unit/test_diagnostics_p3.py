"""Fixture-only checks for the diagnostic interface."""

import json

import typer
from typer.testing import CliRunner

from vr_platform import diagnostics
from vr_platform.cli_diagnostics import register


def test_all_commands_registered(monkeypatch) -> None:
    monkeypatch.setattr(
        "vr_platform.cli_diagnostics.collect",
        lambda section, **kw: {"section": section},
    )
    app = typer.Typer()
    register(app)
    for section in diagnostics.SECTIONS:
        result = CliRunner().invoke(app, [section])
        assert result.exit_code == 0
        assert json.loads(result.stdout)["section"] == section


def test_display_parser(monkeypatch) -> None:
    monkeypatch.setattr(
        diagnostics,
        "_command",
        lambda name: (
            "Output: 1 DP-1 ignored\n enabled\n connected\n Modes: 1:3840x2160@30.00*!"
        ),
    )
    result = diagnostics.collect("displays")
    display = result["displays"][0]
    assert display["name"] == "DP-1"
    assert display["enabled"] is True
    assert display["connected"] is True
    assert display["mode"] == "3840x2160@30.00"
    assert display["resolution"] == "3840x2160"
    assert display["hz"] == "30.00"
    assert "scale" in display
    assert "priority" in display
    assert "geometry" in display


def test_unknown_display(monkeypatch) -> None:
    monkeypatch.setattr(diagnostics, "_command", lambda name: None)
    result = diagnostics.collect("displays")
    assert result["status"] == "UNKNOWN"
    assert "reason" in result
    assert isinstance(result["reason"], str)


def test_no_hardware_claim(monkeypatch) -> None:
    monkeypatch.setattr(diagnostics, "_command", lambda name: None)
    assert diagnostics.collect("health")["hardware_verified"] is False


def test_api_routes(monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vr_platform.api_diagnostics import register as register_api

    monkeypatch.setattr(
        "vr_platform.api_diagnostics.collect", lambda section: {"section": section}
    )
    app = FastAPI()
    register_api(app)
    with TestClient(app) as client:
        for section in ("health", "gpu", "displays", "session", "diagnostics", "audit"):
            response = client.get(f"/api/v1/{section}")
            assert response.status_code == 200
            assert response.json() == {"section": section}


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

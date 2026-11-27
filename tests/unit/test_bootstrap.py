"""Bootstrap unit tests."""

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vr_platform import __version__
from vr_platform.api import app as api_app
from vr_platform.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_status() -> None:
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    assert "MODE=READ_ONLY" in result.stdout
    assert "HARDWARE_VERIFIED=NO" in result.stdout


def test_health() -> None:
    with TestClient(api_app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "scope": "api_liveness",
        "hardware_verified": "no",
        "mode": "read_only",
    }

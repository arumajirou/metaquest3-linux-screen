"""Read-only API registration; no server is started here."""

from collections.abc import Callable

from fastapi import FastAPI

from vr_platform.diagnostics import Result, collect


def _handler(section: str) -> Callable[[], Result]:
    def endpoint() -> Result:
        return collect(section)

    return endpoint


def register(app: FastAPI) -> None:
    for section in ("health", "gpu", "displays", "session", "diagnostics", "audit"):
        app.add_api_route(
            f"/api/v1/{section}", _handler(section), methods=["GET"], name=section
        )

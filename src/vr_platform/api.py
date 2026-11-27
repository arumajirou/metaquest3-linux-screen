"""Bootstrap API."""

from fastapi import FastAPI

from vr_platform import __version__
from vr_platform.api_diagnostics import register

app = FastAPI(
    title="VR Platform",
    version=__version__,
)


@app.get("/health")
def health() -> dict[str, str]:
    """Return API liveness only."""
    return {
        "status": "ok",
        "scope": "api_liveness",
        "hardware_verified": "no",
        "mode": "read_only",
    }


register(app)

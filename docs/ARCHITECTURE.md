# Architecture

Status: PROPOSED

Control Plane:
- Python
- Typer CLI
- FastAPI REST API
- Pydantic schemas
- HTMX Web UI

Core Managers:
- Display
- GPU
- Encoder
- Network
- Session
- Health
- Recovery
- Configuration
- Security
- Benchmark
- Auto-tuning

Adapter Layer:
- WiVRn
- WayVR
- OpenXR
- KWin
- KScreen
- PipeWire
- Flatpak
- systemd

Data and Observability:
- SQLite
- DuckDB
- Prometheus
- Grafana
- OpenTelemetry
- MLflow
- Optuna

Safety:
- Read-only discovery by default.
- Transactional configuration changes.
- Explicit approval for production changes.
- Allowlisted commands and validated arguments.
- Bounded recovery and rollback.
- Secret masking.
- GPU identity validation.

Technology selections remain provisional
until compatibility checks are completed.

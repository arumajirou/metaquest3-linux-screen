"""Register diagnostic CLI commands."""

import json
from collections.abc import Callable

import typer

from vr_platform.diagnostics import SECTIONS, collect


def _handler(section: str) -> Callable[[], None]:
    def command() -> None:
        typer.echo(json.dumps(collect(section, record=True), indent=2))

    return command


def register(app: typer.Typer) -> None:
    for section in SECTIONS:
        app.command(name=section)(_handler(section))

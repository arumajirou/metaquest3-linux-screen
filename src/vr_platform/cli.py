"""Read-only bootstrap CLI."""

import typer

from vr_platform import __version__
from vr_platform.cli_diagnostics import register

app = typer.Typer(
    help="Safe Linux VR management platform.",
    no_args_is_help=True,
)


@app.command()
def version() -> None:
    """Show platform version."""
    typer.echo(__version__)


@app.command()
def status() -> None:
    """Show bootstrap status."""
    typer.echo("STATUS=PROPOSED")
    typer.echo("MODE=READ_ONLY")
    typer.echo("HARDWARE_VERIFIED=NO")


register(app)


if __name__ == "__main__":
    app()

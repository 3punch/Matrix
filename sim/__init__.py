"""Simulation configuration, clock and scheduler."""

from importlib.metadata import PackageNotFoundError, version


def get_version() -> str:
    """Return the installed release version, or the source fallback for a clean checkout."""
    try:
        return version("matrix-ai-university")
    except PackageNotFoundError:
        return "0.1.0"

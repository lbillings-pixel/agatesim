"""agatesim: simulation of natural agate formation in nodules and seams."""

from typing import Any


def __getattr__(name: str) -> Any:
    """`__version__` on first use (PEP 562): reading the installed metadata imports the
    email and urllib packages, about 0.6 s at each start in a phone's browser, where
    nodule's app never asks for it (ADR 0098)."""
    if name == "__version__":
        from importlib.metadata import version

        value = version("agatesim")
        globals()["__version__"] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

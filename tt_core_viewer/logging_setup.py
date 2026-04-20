"""Logging setup for tt-core-viewer.

All log output goes to stderr (stdout is reserved for the Textual TUI).
"""

from __future__ import annotations

import logging
import sys

_LEVEL_MAP: dict[str, int] = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


def configure_logging(level: str = "info") -> logging.Logger:
    """Configure the tt_core_viewer logger to emit to stderr at the given level.

    Safe to call multiple times; it clears existing handlers on the root logger.
    """
    lvl = _LEVEL_MAP.get(level.lower(), logging.INFO)
    logger = logging.getLogger("tt_core_viewer")
    logger.setLevel(lvl)

    # Remove any pre-existing handlers (e.g. from repeated calls or test fixtures).
    for h in list(logger.handlers):
        logger.removeHandler(h)

    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setLevel(lvl)
    fmt = logging.Formatter(
        fmt="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger() -> logging.Logger:
    return logging.getLogger("tt_core_viewer")

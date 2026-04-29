"""Command-line interface for tt-core-viewer.

The CLI itself never imports hardware modules. `--help` and `--version` must
work on any machine, including those with no Tenstorrent hardware or drivers.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from tt_core_viewer import __version__
from tt_core_viewer.logging_setup import configure_logging, get_logger
from tt_core_viewer.model import Mode

VALID_MODES = tuple(m.value for m in Mode)
VALID_ARCHES = ("blackhole", "wormhole")
VALID_LAYOUTS = ("tile",)
VALID_LOG_LEVELS = ("debug", "info", "warn", "error")


@dataclass
class Config:
    """Validated CLI config."""

    mode: Mode
    arch: str | None = None              # None means auto-detect
    refresh_rate: float = 1.0
    layout: str = "tile"
    log_level: str = "info"


def build_parser() -> argparse.ArgumentParser:
    """Construct the argparse parser."""
    parser = argparse.ArgumentParser(
        prog="tt-core-viewer",
        description=(
            "Per-core Tensix utilization viewer for Tenstorrent devices. "
            "Three modes: live (non-invasive live telemetry), profiler (ttnn "
            "post-run data), full (invasive per-core FPU/SFPU sampling)."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=VALID_MODES,
        required=True,
        help=(
            "Telemetry mode (required). "
            "'live' = non-invasive real-time board telemetry, safe. "
            "'profiler' = post-run ttnn perf data. "
            "'full' = invasive per-core FPU/SFPU counter sampling "
            "(can perturb workloads; opt-in)."
        ),
    )
    parser.add_argument(
        "--arch",
        choices=VALID_ARCHES,
        default=None,
        help="Force architecture (strict-fail on mismatch). Omit to auto-detect.",
    )
    parser.add_argument(
        "--refresh-rate",
        type=float,
        default=1.0,
        help="Refresh interval in seconds (> 0). Default: 1.0.",
    )
    parser.add_argument(
        "--layout",
        choices=VALID_LAYOUTS,
        default="tile",
        help="Multi-chip layout. Only 'tile' in V1.",
    )
    parser.add_argument(
        "--log-level",
        choices=VALID_LOG_LEVELS,
        default="info",
        help="Stdlib logging level for stderr output. Default: info.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print version (and detected topology if HW present) and exit.",
    )
    return parser


def parse_and_validate(argv: Sequence[str]) -> Config:
    """Parse argv and return a validated Config.

    Raises SystemExit on invalid args (argparse default) or on refresh-rate <= 0.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.refresh_rate <= 0:
        parser.error(f"--refresh-rate must be > 0 (got {args.refresh_rate})")

    return Config(
        mode=Mode(args.mode),
        arch=args.arch,
        refresh_rate=float(args.refresh_rate),
        layout=args.layout,
        log_level=args.log_level,
    )


def _print_version() -> None:
    """Print version. Topology probe is opt-in via env var to avoid driver crashes.

    Some pyluwen/tt_umd versions segfault in-process when probing devices on
    hosts with Tenstorrent hardware. `--version` must never take down the
    interpreter, so the probe runs only when TT_VIEWER_PROBE_ON_VERSION=1.
    """
    import os

    topology_suffix = ""
    if os.environ.get("TT_VIEWER_PROBE_ON_VERSION") == "1":
        try:
            from tt_core_viewer.detect import detect_chipset  # lazy
            chipset = detect_chipset(arch_filter=None)
            topology_suffix = f" (detected: {chipset.topology.value}, {chipset.arch.value})"
        except Exception:  # pragma: no cover - depends on HW
            pass
    print(f"tt-core-viewer {__version__}{topology_suffix}")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint. Returns exit code."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Handle --version specially: we don't want it to require --mode.
    if "--version" in raw_argv:
        _print_version()
        return 0

    try:
        config = parse_and_validate(raw_argv)
    except SystemExit as e:
        # argparse already printed its error to stderr.
        return int(e.code) if isinstance(e.code, int) else 2

    configure_logging(config.log_level)
    logger = get_logger()
    logger.info(
        "tt-core-viewer %s starting: mode=%s arch=%s refresh_rate=%.3fs layout=%s",
        __version__,
        config.mode.value,
        config.arch or "auto",
        config.refresh_rate,
        config.layout,
    )

    # Launch the Textual app. Imports are deferred so --help/--version work without deps.
    try:
        from tt_core_viewer.app import run_app
    except Exception as exc:
        logger.error("Failed to import app (missing dependency?): %s", exc)
        print(f"Error: failed to import app: {exc}", file=sys.stderr)
        return 2

    try:
        return run_app(config)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        logger.error("Fatal error: %s", exc)
        print(f"Error: {exc}", file=sys.stderr)
        return 1

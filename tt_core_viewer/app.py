"""Textual application shell for tt-core-viewer.

All HW and telemetry imports are deferred to runtime so the CLI itself remains
lightweight.

Design §2.1 (canvas), §3.1 (top bar), §3.5 (bottom bar), §7.1 (wiring).
"""

from __future__ import annotations

import signal
import sys
import time
from collections import deque
from typing import Any

from tt_core_viewer import __version__
from tt_core_viewer.cli import Config
from tt_core_viewer.logging_setup import get_logger
from tt_core_viewer.model import CellStatus, ChipSet, Mode, SizeMode

logger = get_logger()


def _build_telemetry(mode: Mode) -> Any:
    """Construct the right telemetry source for a mode. Raises on import failure.

    CLI/user framing (what ``--mode`` means to the user):
      * ``--mode live`` -- live telemetry; non-invasive, real-time board-level
        reads (ARC/SMBus). Safe to leave running.
      * ``--mode full`` -- full detail; invasive per-core FPU/SFPU counter
        sampling over the NOC. Can perturb or hang cards; opt-in.
      * ``--mode profiler`` -- post-run ttnn profiler data.

    LEGACY INTERNAL NAMING (not yet renamed):
      * ``FullTelemetrySource`` (in ``telemetry/full.py``) is the SAFE source
        behind ``--mode live``.
      * ``LiveTelemetrySource`` (in ``telemetry/live.py``) is the INVASIVE
        source behind ``--mode full``.
    The class/file names will be renamed in a follow-up to match the CLI
    flags. Until then, this function is the single source of truth for the
    mapping and the comments here explain the swap.
    """
    if mode == Mode.LIVE:
        # "live mode" in the CLI = non-invasive board telemetry.
        from tt_core_viewer.telemetry.full import FullTelemetrySource
        return FullTelemetrySource()
    if mode == Mode.FULL:
        # "full mode" in the CLI = invasive per-core sampling.
        from tt_core_viewer.telemetry.live import LiveTelemetrySource
        return LiveTelemetrySource()
    if mode == Mode.PROFILER:
        from tt_core_viewer.telemetry.profiler import ProfilerTelemetrySource
        return ProfilerTelemetrySource()
    raise ValueError(f"Unknown mode: {mode}")


def _release_chipset(chipset: ChipSet | None) -> None:
    """Best-effort release of device handles on shutdown.

    IMPORTANT: we intentionally do NOT call ``set_power_state(False)`` here.
    On pyluwen that method puts the chip into a low-power state that persists
    across process lifetimes -- subsequent tt-core-viewer runs would then see
    zeroed telemetry until something re-wakes the device. We only release
    handles via close()/release() when those are available; skipping cleanup
    entirely is fine because the kernel reclaims file descriptors on exit.
    """
    if chipset is None:
        return
    for chip in chipset.chips:
        dev = chip.tt_device
        if dev is None:
            continue
        for method in ("close", "release"):
            fn = getattr(dev, method, None)
            if fn is None:
                continue
            try:
                fn()
                break
            except Exception as e:
                logger.debug("chip %d %s() failed: %s", chip.chip_id, method, e)


def _install_signal_handlers(app: Any, chipset_ref: list[ChipSet | None]) -> None:
    """Register SIGTERM/SIGINT to shutdown the app and release devices."""

    def _handler(signum, frame):
        logger.info("received signal %d, shutting down", signum)
        try:
            app.exit()
        except Exception as e:
            logger.debug("app.exit() failed during signal handler: %s", e)
        _release_chipset(chipset_ref[0])

    try:
        signal.signal(signal.SIGTERM, _handler)
        signal.signal(signal.SIGINT, _handler)
    except ValueError:
        # Raised if not in main thread; safe to ignore.
        pass


def _count_states(chipset: ChipSet) -> tuple[int, int, int, int]:
    """Return (active, skipped, harvested, tensix_total) across all chips."""
    active = skipped = harvested = total = 0
    for chip in chipset.chips:
        for row in chip.grid.cells:
            for cell in row:
                if cell.status == CellStatus.ACTIVE:
                    active += 1
                    total += 1
                elif cell.status == CellStatus.BUSY_SKIPPED:
                    skipped += 1
                    total += 1
                elif cell.status == CellStatus.HARVESTED:
                    harvested += 1
                    total += 1
    return active, skipped, harvested, total


def run_app(config: Config) -> int:
    """Launch the Textual app. Returns process exit code."""

    # Detect the chipset first so errors are reported cleanly (no TUI takeover).
    try:
        from tt_core_viewer.detect import detect_chipset
    except Exception as e:
        logger.error("Failed to import detect module: %s", e)
        print(f"Error: {e}", file=sys.stderr)
        return 2

    try:
        chipset = detect_chipset(arch_filter=config.arch)
    except Exception as e:
        logger.error("Device detection failed: %s", e)
        print(f"Error: {e}", file=sys.stderr)
        return 2

    logger.info(
        "Detected topology=%s arch=%s chips=%d",
        chipset.topology.value,
        chipset.arch.value,
        len(chipset.chips),
    )

    # Defensive: wake any chip that a prior run may have parked in low-power.
    for chip in chipset.chips:
        fn = getattr(chip.tt_device, "set_power_state", None)
        if callable(fn):
            try:
                fn(True)
            except Exception as e:
                logger.debug("chip %d set_power_state(True) failed: %s", chip.chip_id, e)

    # Build telemetry source before launching TUI so import errors surface cleanly.
    try:
        telemetry = _build_telemetry(config.mode)
    except Exception as e:
        logger.error("Failed to init telemetry for mode=%s: %s", config.mode.value, e)
        print(f"Error: {e}", file=sys.stderr)
        return 2

    # Full mode (invasive per-core sampling): validate arch guard + feasibility.
    # See `_build_telemetry` for the CLI <-> internal naming swap.
    if config.mode == Mode.FULL:
        from tt_core_viewer.detect import validate_arch_guard
        try:
            validate_arch_guard(chipset.arch)
        except Exception as e:
            logger.error("%s", e)
            print(f"Error: {e}", file=sys.stderr)
            return 2
        try:
            telemetry.check_feasibility(chipset, config.refresh_rate)
        except Exception as e:
            logger.debug("feasibility check failed: %s", e)

    # Import Textual here (deferred).
    try:
        from textual.app import App, ComposeResult
        from textual.containers import Vertical
        from textual.widgets import Static
    except ImportError as e:
        logger.error("Textual is not installed: %s", e)
        print(f"Error: {e}", file=sys.stderr)
        return 2

    from tt_core_viewer.layout import render_gate as rg
    from tt_core_viewer.layout.color import (
        ACCENT,
        ACCENT_HI,
        BG,
        ERR,
        FG,
        FG_MUTED,
        FG_SOFT,
        GRADIENT,
        OK,
        WARN,
    )
    from tt_core_viewer.layout.grid import MultiChipGrid

    HELP_TEXT = (
        " tt-core-viewer help\n"
        " \n"
        " P1 grid legibility first -- chrome gets what cells don't need.\n"
        " P2 safety invariant is surfaced (magenta = BUSY_SKIPPED on live).\n"
        " P3 graceful degradation, never a hard fail.\n"
        " P4 minimal chrome, maximum signal.\n"
        " \n"
        " keys\n"
        "   q  quit\n"
        "   p  pause / resume\n"
        "   m  mode       (restart required; placeholder)\n"
        "   c  cycle size (REGULAR -> COMPACT -> MICRO)\n"
        "   ?  this help  (any key dismisses)\n"
    )

    class TTCoreViewerApp(App):
        TITLE = "tt-core-viewer"
        SUB_TITLE = f"mode={config.mode.value}"
        CSS = f"""
        Screen {{ background: {BG}; color: {FG}; }}
        #topbar  {{ color: {FG_SOFT}; height: 2; padding: 0 1; }}
        #bottombar {{ color: {FG_SOFT}; height: 3; padding: 0 1; }}
        #gate   {{ color: {ACCENT}; }}
        #help_overlay {{ color: {FG}; background: {BG}; padding: 1 2; }}
        #flash  {{ color: {WARN}; height: 1; }}
        """

        BINDINGS = [
            ("q", "quit", "Quit"),
            ("p", "pause", "Pause"),
            ("m", "mode", "Mode"),
            ("c", "cycle_size", "Cycle size"),
            ("question_mark", "help", "Help"),
        ]

        def __init__(self, chipset: ChipSet, telemetry: Any, config: Config) -> None:
            super().__init__()
            self._chipset = chipset
            self._telemetry = telemetry
            self._config = config
            self._topbar: Static | None = None
            self._bottombar: Static | None = None
            self._gate_widget: Static | None = None
            self._grid_widget: MultiChipGrid | None = None
            self._flash: Static | None = None
            self._help_overlay: Static | None = None
            self._paused: bool = False
            self._tick_ms_hist: deque[float] = deque(maxlen=10)
            self._scan_ms_hist: deque[float] = deque(maxlen=10)
            self._last_gate = None
            self._forced_mode: SizeMode | None = None
            self._current_size_mode: SizeMode = SizeMode.REGULAR

        def compose(self) -> ComposeResult:  # type: ignore[override]
            with Vertical():
                self._topbar = Static("", id="topbar", markup=True)
                yield self._topbar
                self._flash = Static("", id="flash")
                yield self._flash
                self._gate_widget = Static("", id="gate")
                yield self._gate_widget
                self._grid_widget = MultiChipGrid(
                    self._chipset,
                    cell_width=2,
                    size_mode=SizeMode.REGULAR,
                    source=self._telemetry,
                )
                yield self._grid_widget
                self._bottombar = Static("", id="bottombar", markup=True)
                yield self._bottombar
                self._help_overlay = Static("", id="help_overlay")
                self._help_overlay.display = False
                yield self._help_overlay

        def on_mount(self) -> None:
            self._check_gate()
            self._update_bars()
            self._tick_timer = self.set_interval(self._config.refresh_rate, self._tick)

        def on_resize(self, event) -> None:  # type: ignore[override]
            self._check_gate()
            self._update_bars()

        def on_key(self, event) -> None:  # type: ignore[override]
            if self._help_overlay is not None and self._help_overlay.display:
                self._help_overlay.display = False
                event.stop()

        # --- Actions ---
        def action_pause(self) -> None:
            self._paused = not self._paused
            self._update_bars()

        def action_mode(self) -> None:
            # Mode switch at runtime is not in scope; flash a hint.
            self._flash_message("mode switch requires restart")

        def action_cycle_size(self) -> None:
            # REGULAR -> COMPACT -> MICRO -> REGULAR ...
            order = [SizeMode.REGULAR, SizeMode.COMPACT, SizeMode.MICRO]
            idx = order.index(self._forced_mode) if self._forced_mode in order else order.index(self._current_size_mode)
            self._forced_mode = order[(idx + 1) % len(order)]
            self._flash_message(f"size mode forced: {self._forced_mode.value}")
            self._check_gate()

        def action_help(self) -> None:
            if self._help_overlay is None:
                return
            self._help_overlay.update(HELP_TEXT)
            self._help_overlay.display = True

        # --- Helpers ---
        def _flash_message(self, msg: str) -> None:
            if self._flash is not None:
                self._flash.update(msg)

        def _check_gate(self) -> None:
            cols, rows = self.size.width, self.size.height
            result = rg.check(
                self._chipset,
                cols,
                rows,
                forced_mode=self._forced_mode,
            )
            self._last_gate = result
            self._current_size_mode = result.size_mode
            if self._gate_widget is not None:
                if result.passed:
                    self._gate_widget.update("")
                    self._gate_widget.display = False
                else:
                    box = rg.render_gate_box(result, cols, rows, self._chipset)
                    self._gate_widget.update(box)
                    self._gate_widget.display = True
            if self._grid_widget is not None:
                self._grid_widget.display = result.passed
                self._grid_widget.set_cell_width(result.cell_width)
                self._grid_widget.set_size_mode(result.size_mode)

        def _avg_ms(self, hist: deque[float]) -> float:
            return sum(hist) / len(hist) if hist else 0.0

        def _update_bars(self) -> None:
            if self._topbar is not None:
                tick_ms = self._avg_ms(self._tick_ms_hist)
                scan_ms = self._avg_ms(self._scan_ms_hist)
                fps = 1000.0 / tick_ms if tick_ms > 0 else 0.0
                status = "paused" if self._paused else "healthy"
                dot_color = WARN if self._paused else OK
                rate_hz = 1.0 / max(1e-3, self._config.refresh_rate)
                size_tag = self._current_size_mode.value
                row1 = (
                    f"[{ACCENT} bold]tt-core-viewer {__version__}[/]  "
                    f"[{FG_SOFT}]{self._chipset.arch.value} \u00b7 {self._chipset.topology.value} \u00b7 "
                    f"{len(self._chipset.chips)} chips[/]  "
                    f"[{ACCENT_HI}]{self._config.mode.value}[/] "
                    f"[{FG_MUTED}]@ {rate_hz:.0f} Hz \u00b7 {size_tag}[/]"
                )
                row2 = (
                    f"                [{FG_MUTED}]tick {tick_ms:.0f} ms \u00b7 "
                    f"scan {scan_ms:.1f} ms \u00b7 {fps:.1f} fps[/]    "
                    f"[{dot_color}]\u25cf[/] [{FG_SOFT}]{status}[/]"
                )
                self._topbar.update(f"{row1}\n{row2}")
            if self._bottombar is not None:
                active, skipped, harvested, total = _count_states(self._chipset)
                pct = (active / total * 100.0) if total else 0.0
                legend_blocks = "".join(f"[{c}]\u2589[/]" for c in GRADIENT)
                row1 = (
                    f"[{OK}]ACTIVE {active}[/] [{FG_MUTED}]({pct:.1f}%)[/]   "
                    f"[{ERR if skipped else FG_MUTED}]SKIPPED {skipped}[/]   "
                    f"[{FG_MUTED}]HARVESTED {harvested}[/]    "
                    f"[{FG_MUTED}]legend:[/] {legend_blocks} [{FG_MUTED}]idle\u2192hot[/]"
                )
                row2 = (
                    f"[{FG_MUTED}]\u258c skipped  \u258c harvested[/]"
                    "                                "
                    f"[{FG_SOFT}][q] quit \u00b7 [p] pause \u00b7 [m] mode \u00b7 [c] cycle size \u00b7 [?] help[/]"
                )
                self._bottombar.update(f"{row1}\n{row2}")

        def _tick(self) -> None:
            # Always re-poll the terminal dims each tick. Textual's on_resize
            # does not always fire (tmux pane splits, some window managers),
            # so we can't rely on it alone -- otherwise the gate box stays
            # frozen on the previous size and never clears after the user
            # actually resizes big enough.
            self._check_gate()
            if self._paused:
                self._update_bars()
                return
            t0 = time.perf_counter()
            scan_ms = 0.0
            try:
                t_scan0 = time.perf_counter()
                self._telemetry.sample(self._chipset)
                scan_ms = (time.perf_counter() - t_scan0) * 1000.0
            except Exception as e:
                logger.warning("telemetry sample failed: %s", e)
            if self._grid_widget is not None:
                self._grid_widget.refresh_chips(self._chipset)
            tick_ms = (time.perf_counter() - t0) * 1000.0
            self._tick_ms_hist.append(tick_ms)
            self._scan_ms_hist.append(scan_ms)
            self._update_bars()

    app = TTCoreViewerApp(chipset=chipset, telemetry=telemetry, config=config)

    chipset_ref: list[ChipSet | None] = [chipset]
    _install_signal_handlers(app, chipset_ref)

    try:
        app.run()
    finally:
        _release_chipset(chipset)
        try:
            telemetry.close()
        except Exception as e:
            logger.debug("telemetry.close() failed on shutdown: %s", e)
    return 0

"""Abstract telemetry source contract.

Also hosts the per-chip × per-metric ring-buffer history store (design §7.3):
history lives here so SizeMode/mode swaps don't wipe it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from tt_core_viewer.layout.sparkline import Sparkline
from tt_core_viewer.model import CellMetric, ChipSet

# Default ring-buffer depth for the telemetry strip. §7.3: 12 samples.
DEFAULT_SPARKLINE_CAPACITY: int = 12

# Metric names the chip-panel telemetry strip knows how to render.
STRIP_METRICS: tuple[str, ...] = ("aiclk", "asic_temperature", "power", "util")


class TelemetrySource(ABC):
    """Abstract base for all telemetry/sampling modes.

    sample() populates per-cell metrics on the chipset's grids in-place and
    returns a mapping {chip_id: [CellMetric, ...]} for convenience.

    Subclasses MAY call :meth:`push_sample` each tick with metric values they
    observe, to feed sparklines in the UI. History is kept here (not on the
    widget) so SizeMode/mode swaps don't wipe it.
    """

    is_invasive: bool = False

    def __init__(self, sparkline_capacity: int = DEFAULT_SPARKLINE_CAPACITY) -> None:
        # Lazy dict so subclasses don't have to call super().__init__() just
        # to get history. Keyed by (chip_id, metric_name).
        self._sparkline_capacity = sparkline_capacity
        self._history: dict[tuple[int, str], Sparkline] = {}

    def history(self, chip_id: int, metric: str) -> Sparkline:
        """Return (creating on demand) the ring buffer for a chip+metric pair."""
        # Subclasses that forgot to call super().__init__ still work.
        if not hasattr(self, "_history") or self._history is None:
            self._history = {}
            self._sparkline_capacity = DEFAULT_SPARKLINE_CAPACITY  # type: ignore[attr-defined]
        key = (chip_id, metric)
        sp = self._history.get(key)
        if sp is None:
            sp = Sparkline(capacity=self._sparkline_capacity)
            self._history[key] = sp
        return sp

    def push_sample(self, chip_id: int, metric: str, value: float | None) -> None:
        """Append one value to the (chip_id, metric) ring buffer."""
        self.history(chip_id, metric).push(value)

    @abstractmethod
    def sample(self, chipset: ChipSet) -> dict[int, list[CellMetric]]:
        """Gather one tick of telemetry for all chips in `chipset`."""

    @abstractmethod
    def estimate_scan_time_us(self, chipset: ChipSet) -> float:
        """Return the estimated per-tick scan cost in microseconds."""

    def check_feasibility(self, chipset: ChipSet, refresh_rate_s: float) -> bool:
        """Verify that the scan budget fits the refresh interval.

        Default is no-op (always feasible); invasive modes override to log a
        warning when the estimated scan time exceeds `refresh_rate_s`.
        """
        return True

    def close(self) -> None:
        """Optional cleanup hook (release handles, stop counters, etc.)."""
        return None

"""Profiler telemetry source.

Lazy-imports `ttnn` and reads `ttnn.get_latest_programs_perf_data()` each tick.
Maps program-level analysis data to per-chip utilization; per-core breakdown
is a V2 follow-up.
"""

from __future__ import annotations

from typing import Any

from tt_core_viewer.logging_setup import get_logger
from tt_core_viewer.model import CellMetric, CellStatus, ChipSet
from tt_core_viewer.telemetry.base import TelemetrySource

logger = get_logger()


class TtnnNotInstalledError(RuntimeError):
    """ttnn / tt-metal is not importable."""


def _try_import_ttnn() -> Any | None:
    try:
        import ttnn  # type: ignore
        return ttnn
    except ImportError:
        return None


class ProfilerTelemetrySource(TelemetrySource):
    """Reads host-side profiler state; does not touch the device."""

    is_invasive = False

    def __init__(self) -> None:
        super().__init__()
        self._ttnn = _try_import_ttnn()
        if self._ttnn is None:
            raise TtnnNotInstalledError(
                "ttnn not found; profiler mode requires tt-metal to be installed."
            )

    def sample(self, chipset: ChipSet) -> dict[int, list[CellMetric]]:
        out: dict[int, list[CellMetric]] = {}
        try:
            data = self._ttnn.get_latest_programs_perf_data()
        except Exception as e:
            logger.warning("ttnn.get_latest_programs_perf_data failed: %s", e)
            data = None

        # Approximate per-chip utilization from program-level duration if present.
        chip_util: dict[int, float] = {}
        if data is not None:
            try:
                for entry in data:
                    chip_id = int(getattr(entry, "device_id", 0))
                    duration = float(getattr(entry, "duration_ns", 0) or 0)
                    core_count = int(getattr(entry, "core_count", 1) or 1)
                    # Crude utilization signal: more busy cores -> higher util.
                    chip_util[chip_id] = chip_util.get(chip_id, 0.0) + (core_count / max(1, duration))
            except Exception as e:
                logger.debug("profiler data iteration failed: %s", e)

        for chip in chipset.chips:
            util = min(1.0, chip_util.get(chip.chip_id, 0.0))
            metrics: list[CellMetric] = []
            for row in chip.grid.cells:
                for cell in row:
                    if cell.status != CellStatus.ACTIVE:
                        continue
                    metric = CellMetric(overall_pct=util)
                    cell.metric = metric
                    metrics.append(metric)
            out[chip.chip_id] = metrics
            self.push_sample(chip.chip_id, "util", util)
            self.push_sample(chip.chip_id, "aiclk", None)
            self.push_sample(chip.chip_id, "asic_temperature", None)
            self.push_sample(chip.chip_id, "power", None)
        return out

    def estimate_scan_time_us(self, chipset: ChipSet) -> float:
        return 5000.0  # host-side only

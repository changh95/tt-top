"""Live (invasive) telemetry source.

Samples Tensix perf counters via `noc_read32`/`noc_write32`. Before each core
sample, calls `tt_device.get_risc_reset_state(core_x, core_y)`; if the core is
not fully in reset (i.e., running a kernel), the cell is marked BUSY_SKIPPED
to avoid corrupting the kernel's counter-sharing protocol.

Safety policy
-------------
Pyluwen chip handles do NOT expose `get_risc_reset_state`. The safety invariant
is that we NEVER write perf-counter registers to a core we can't verify is idle,
because doing so would corrupt a running kernel's counter-sync protocol.

- ``safety_policy="strict"`` (default): if we cannot verify reset state, mark
  every Tensix cell BUSY_SKIPPED and do not issue any NOC write. This is the
  safe default; live mode effectively produces no data, which is correct.

- ``safety_policy="best_effort"``: not recommended; attempts the sample anyway.
  Reserved for explicit user opt-in (future ``--unsafe-live`` flag).
"""

from __future__ import annotations

import time
from typing import Any

from tt_core_viewer.constants import (
    FPU_OR_SFPU_INSTRN_COUNTER_SEL,
    LIVE_MODE_BANNER,
    LIVE_PER_CORE_SCAN_US,
    PERF_CNT_OFFSETS,
    RISCV_DEBUG_REGS_BASE,
)
from tt_core_viewer.logging_setup import get_logger
from tt_core_viewer.model import CellMetric, CellStatus, Chip, ChipSet
from tt_core_viewer.telemetry.base import TelemetrySource

logger = get_logger()

_VALID_POLICIES = ("strict", "best_effort")


def _reg_addr(name: str) -> int:
    return RISCV_DEBUG_REGS_BASE + PERF_CNT_OFFSETS[name]


def _core_is_in_reset(reset_state: Any) -> bool:
    """Translate a get_risc_reset_state() result into a boolean.

    The binding returns a bitmask or enum. If all RISC-V cores (brisc/ncrisc/
    trisc0/1/2) are in reset, the Tensix core is idle and safe to sample.
    We accept several shapes defensively:
      - int: 0 means all-out-of-reset on some APIs, others treat the sum differently.
        We treat "all bits set" (0x1F == 31) as fully-in-reset.
      - bool: True == in reset.
      - object with attribute `all_in_reset` or `full_reset`.
    """
    if reset_state is None:
        return False
    if isinstance(reset_state, bool):
        return reset_state
    if isinstance(reset_state, int):
        # Common convention: bit-set per RISC means "in reset". 5 RISCs -> 0x1F.
        return reset_state >= 0x1F
    for attr in ("all_in_reset", "full_reset", "is_full_reset"):
        if hasattr(reset_state, attr):
            val = getattr(reset_state, attr)
            if callable(val):
                try:
                    return bool(val())
                except Exception:
                    continue
            return bool(val)
    return False


class LiveTelemetrySource(TelemetrySource):
    """Invasive per-core Tensix perf-counter sampling."""

    is_invasive = True
    banner: str = LIVE_MODE_BANNER

    def __init__(
        self,
        sample_interval_us: int = 1000,
        safety_policy: str = "strict",
    ) -> None:
        if safety_policy not in _VALID_POLICIES:
            raise ValueError(
                f"safety_policy must be one of {_VALID_POLICIES} (got {safety_policy!r})"
            )
        super().__init__()
        self._sample_interval_us = sample_interval_us
        self._safety_policy = safety_policy
        # Log the "no reset check available" warning once per chip_id per session.
        self._warned_no_reset_check: set[int] = set()

    def estimate_scan_time_us(self, chipset: ChipSet) -> float:
        """Estimated scan time = sum(tensix_core_count) * 5 NOC ops * ~3us each.

        We use the constant LIVE_PER_CORE_SCAN_US (= 15us per core) to express
        this as `tensix_core_count * 5 * 3`.
        """
        total_cores = 0
        for chip in chipset.chips:
            for row in chip.grid.cells:
                for cell in row:
                    if cell.status in (CellStatus.ACTIVE, CellStatus.BUSY_SKIPPED):
                        total_cores += 1
        return float(total_cores * LIVE_PER_CORE_SCAN_US)

    def check_feasibility(self, chipset: ChipSet, refresh_rate_s: float) -> bool:
        """Log a warning if the scan budget exceeds the requested refresh interval.

        Returns True if feasible, False if the warning was logged.
        """
        scan_us = self.estimate_scan_time_us(chipset)
        budget_us = refresh_rate_s * 1_000_000.0
        if scan_us > budget_us:
            effective_hz = 1_000_000.0 / max(1.0, scan_us)
            logger.warning(
                "at --refresh-rate %.3f, scan time %.1fms exceeds budget %.1fms "
                "-- effective rate will degrade to ~%.2f Hz",
                refresh_rate_s,
                scan_us / 1000.0,
                budget_us / 1000.0,
                effective_hz,
            )
            return False
        return True

    def _handle_supports_reset_check(self, tt_device: Any) -> bool:
        """True iff the handle exposes `get_risc_reset_state`."""
        return hasattr(tt_device, "get_risc_reset_state")

    def _sample_core(self, tt_device: Any, core_x: int, core_y: int) -> CellMetric | None:
        """Sample one core. Returns None if the core is busy / inaccessible."""
        try:
            reset_state = tt_device.get_risc_reset_state(core_x, core_y)
        except Exception as e:
            logger.debug("get_risc_reset_state(%d,%d) failed: %s", core_x, core_y, e)
            return None

        if not _core_is_in_reset(reset_state):
            return None  # BUSY_SKIPPED signaled by None return

        try:
            cfg = (FPU_OR_SFPU_INSTRN_COUNTER_SEL & 0xFFFF)
            tt_device.noc_write32(core_x, core_y, _reg_addr("FPU_MODE"), cfg)
            tt_device.noc_write32(core_x, core_y, _reg_addr("FPU_START_STOP"), 1)
            if self._sample_interval_us > 0:
                time.sleep(self._sample_interval_us / 1_000_000.0)
            tt_device.noc_write32(core_x, core_y, _reg_addr("FPU_START_STOP"), 0)
            cycles = int(tt_device.noc_read32(core_x, core_y, _reg_addr("FPU_OUT_L")))
            count = int(tt_device.noc_read32(core_x, core_y, _reg_addr("FPU_OUT_H")))
        except Exception as e:
            logger.debug("noc_read/write failed on (%d,%d): %s", core_x, core_y, e)
            return None

        if cycles < 0:
            logger.warning("negative cycles reported on (%d,%d): %d", core_x, core_y, cycles)
            return CellMetric(overall_pct=0.0)
        if cycles == 0:
            return CellMetric(overall_pct=0.0)
        pct = min(1.0, count / float(cycles))
        return CellMetric(overall_pct=pct, fpu_pct=pct)

    def _sample_chip(self, chip: Chip) -> list[CellMetric]:
        # Safety check: if the handle can't prove a core is idle, refuse to sample.
        if not self._handle_supports_reset_check(chip.tt_device):
            if self._safety_policy == "strict":
                if chip.chip_id not in self._warned_no_reset_check:
                    logger.warning(
                        "chip %d: handle has no get_risc_reset_state; "
                        "safety_policy='strict' -> marking all Tensix cells BUSY_SKIPPED. "
                        "No NOC writes will be issued. (This is expected on pyluwen-only hosts.)",
                        chip.chip_id,
                    )
                    self._warned_no_reset_check.add(chip.chip_id)
                for row in chip.grid.cells:
                    for cell in row:
                        if cell.status in (CellStatus.ACTIVE, CellStatus.BUSY_SKIPPED):
                            cell.status = CellStatus.BUSY_SKIPPED
                            cell.metric = None
                return []
            else:  # best_effort
                if chip.chip_id not in self._warned_no_reset_check:
                    logger.warning(
                        "chip %d: handle has no get_risc_reset_state; "
                        "safety_policy='best_effort' -> sampling anyway. "
                        "This may corrupt running kernel perf counters.",
                        chip.chip_id,
                    )
                    self._warned_no_reset_check.add(chip.chip_id)

        metrics: list[CellMetric] = []
        for row in chip.grid.cells:
            for cell in row:
                if cell.status == CellStatus.BUSY_SKIPPED:
                    cell.status = CellStatus.ACTIVE
                if cell.status != CellStatus.ACTIVE or cell.core is None:
                    continue
                core_x, core_y = cell.core.translated_coord
                if self._handle_supports_reset_check(chip.tt_device):
                    metric = self._sample_core(chip.tt_device, core_x, core_y)
                else:
                    # best_effort: bypass the reset check and call NOC directly.
                    metric = self._sample_core_unchecked(chip.tt_device, core_x, core_y)
                if metric is None:
                    cell.status = CellStatus.BUSY_SKIPPED
                    cell.metric = None
                else:
                    cell.metric = metric
                    metrics.append(metric)
        return metrics

    def _sample_core_unchecked(
        self, tt_device: Any, core_x: int, core_y: int
    ) -> CellMetric | None:
        """Perform the same NOC-level sampling as `_sample_core` but without the
        reset-state gate. Only reached from `best_effort` safety_policy.
        """
        try:
            cfg = FPU_OR_SFPU_INSTRN_COUNTER_SEL & 0xFFFF
            tt_device.noc_write32(core_x, core_y, _reg_addr("FPU_MODE"), cfg)
            tt_device.noc_write32(core_x, core_y, _reg_addr("FPU_START_STOP"), 1)
            if self._sample_interval_us > 0:
                time.sleep(self._sample_interval_us / 1_000_000.0)
            tt_device.noc_write32(core_x, core_y, _reg_addr("FPU_START_STOP"), 0)
            cycles = int(tt_device.noc_read32(core_x, core_y, _reg_addr("FPU_OUT_L")))
            count = int(tt_device.noc_read32(core_x, core_y, _reg_addr("FPU_OUT_H")))
        except Exception as e:
            logger.debug("noc_read/write failed on (%d,%d): %s", core_x, core_y, e)
            return None

        if cycles <= 0:
            return CellMetric(overall_pct=0.0)
        pct = min(1.0, count / float(cycles))
        return CellMetric(overall_pct=pct, fpu_pct=pct)

    def sample(self, chipset: ChipSet) -> dict[int, list[CellMetric]]:
        # Board-level telemetry (non-invasive) is shared with full mode so
        # the strip (CLK/TEMP/PWR/DRAM/IO), header util%, and infra cell
        # colors light up in live mode too.
        from tt_core_viewer.telemetry.full import (
            is_pyluwen_handle,
            read_pyluwen_board_telemetry,
        )

        out: dict[int, list[CellMetric]] = {}
        for chip in chipset.chips:
            if is_pyluwen_handle(chip.tt_device):
                chip._board_telemetry = read_pyluwen_board_telemetry(chip.tt_device)

            metrics = self._sample_chip(chip)
            out[chip.chip_id] = metrics
            if metrics:
                total = sum(m.overall_pct for m in metrics) / len(metrics)
            else:
                total = 0.0
            self.push_sample(chip.chip_id, "util", total)

            tlm = getattr(chip, "_board_telemetry", None)
            self.push_sample(chip.chip_id, "aiclk",
                             getattr(tlm, "aiclk", None) if tlm else None)
            self.push_sample(chip.chip_id, "asic_temperature",
                             getattr(tlm, "asic_temperature", None) if tlm else None)
            self.push_sample(chip.chip_id, "power",
                             getattr(tlm, "power", None) if tlm else None)
        return out

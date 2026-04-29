"""Live (invasive) telemetry source.

Samples Tensix perf counters via `noc_read32`/`noc_write32`. Before sampling
any core, the soft-reset register is read; only cores with all 5 RISC-V cores
asserted-in-reset are sampled, so we never touch a core mid-kernel and corrupt
its counter state.

Two paths to read the reset state:

1. ``tt_device.get_risc_reset_state(x, y)`` -- present on tt-umd's TTDevice
   (legacy path).
2. ``tt_device.noc_read32(noc_id, x, y, RISCV_SOFT_RESET_ADDR)`` -- pyluwen
   path. We always have this on pyluwen handles, so live mode is no longer
   blocked on hosts where the tt-umd path is unavailable.

Both paths return the same raw soft-reset register value; the bit layout
matches tt::umd::TensixSoftResetOptions and is decoded by ``_reset_state_in_idle``.

Safety policy
-------------
- ``safety_policy="strict"`` (default): cores whose reset state can't be
  verified (read failure or unreachable coord, e.g. Blackhole right-half via
  NOC0) are marked BUSY_SKIPPED and never written to.
- ``safety_policy="best_effort"``: not recommended; bypasses the gate.
  Reserved for an explicit ``--unsafe-live`` opt-in.
"""

from __future__ import annotations

import time
from typing import Any

from tt_core_viewer.constants import (
    ALL_RISCS_IN_RESET_MASK,
    FPU_OR_SFPU_INSTRN_COUNTER_SEL,
    LIVE_MODE_BANNER,
    LIVE_PER_CORE_SCAN_US,
    NOC_UNREACHABLE_SENTINEL,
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


def _reset_state_in_idle(reset_state: Any) -> bool:
    """Decide whether a soft-reset register value indicates 'all RISCs in reset'.

    Both pyluwen and tt-umd return the raw soft-reset register; the relevant
    bits are BRISC|TRISC0|TRISC1|TRISC2|NCRISC = 0x47800. We additionally
    reject 0xffffffff (NOC bus returned garbage -- core unreachable at this
    coordinate, common for Blackhole right-half Tensix accessed via raw NOC0
    coords without translation).

    Defensive shapes for legacy tt-umd test mocks:
      * bool: returned verbatim
      * object with ``.all_in_reset`` / ``.full_reset`` / ``.is_full_reset``
        attribute (possibly callable): returned verbatim
    """
    if reset_state is None:
        return False
    if isinstance(reset_state, bool):
        return reset_state
    if isinstance(reset_state, int):
        if reset_state == NOC_UNREACHABLE_SENTINEL:
            return False
        return (reset_state & ALL_RISCS_IN_RESET_MASK) == ALL_RISCS_IN_RESET_MASK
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


# Back-compat alias: kept so external imports / older tests still work.
_core_is_in_reset = _reset_state_in_idle


def _noc_read32(tt_device: Any, core_x: int, core_y: int, addr: int) -> int:
    """noc_read32 dispatcher.

    Pyluwen's signature is ``(noc_id, x, y, addr)``; tt-umd's is ``(x, y, addr)``.
    We try the pyluwen one first and fall back on TypeError (wrong arity).
    """
    try:
        return int(tt_device.noc_read32(0, core_x, core_y, addr))
    except TypeError:
        return int(tt_device.noc_read32(core_x, core_y, addr))


def _noc_write32(tt_device: Any, core_x: int, core_y: int, addr: int, value: int) -> None:
    """noc_write32 dispatcher (signature differs between pyluwen and tt-umd)."""
    try:
        tt_device.noc_write32(0, core_x, core_y, addr, value)
    except TypeError:
        tt_device.noc_write32(core_x, core_y, addr, value)


def _read_risc_reset_state(tt_device: Any, core_x: int, core_y: int) -> int | None:
    """Read the soft-reset register via the tt-umd ``get_risc_reset_state`` API.

    NOTE: a pyluwen-native fallback via ``noc_read32(RISCV_SOFT_RESET_ADDR)``
    was tried and caused NOC hangs on real hardware (required a card reset).
    Until we understand the failure mode, the fallback is disabled and live
    mode simply refuses to sample on handles without ``get_risc_reset_state``.
    See TODO #1 for the investigation/fix plan.
    """
    if not hasattr(tt_device, "get_risc_reset_state"):
        return None
    try:
        return tt_device.get_risc_reset_state(core_x, core_y)
    except Exception as e:
        logger.debug("get_risc_reset_state(%d,%d) failed: %s", core_x, core_y, e)
        return None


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
        """True iff the handle exposes ``get_risc_reset_state``.

        Pyluwen handles that only expose ``noc_read32`` are NOT treated as
        supporting a reset check -- a NOC-native fallback was tried and hung
        the cards on real hardware (see TODO #1).
        """
        return hasattr(tt_device, "get_risc_reset_state")

    def _sample_core(self, tt_device: Any, core_x: int, core_y: int) -> CellMetric | None:
        """Sample one core. Returns None if the core is busy / inaccessible."""
        reset_state = _read_risc_reset_state(tt_device, core_x, core_y)
        if reset_state is None:
            return None  # read failed -- treat as BUSY_SKIPPED
        if not _reset_state_in_idle(reset_state):
            return None  # not in reset OR unreachable (0xffffffff)

        try:
            cfg = (FPU_OR_SFPU_INSTRN_COUNTER_SEL & 0xFFFF)
            _noc_write32(tt_device, core_x, core_y, _reg_addr("FPU_MODE"), cfg)
            _noc_write32(tt_device, core_x, core_y, _reg_addr("FPU_START_STOP"), 1)
            if self._sample_interval_us > 0:
                time.sleep(self._sample_interval_us / 1_000_000.0)
            _noc_write32(tt_device, core_x, core_y, _reg_addr("FPU_START_STOP"), 0)
            cycles = _noc_read32(tt_device, core_x, core_y, _reg_addr("FPU_OUT_L"))
            count = _noc_read32(tt_device, core_x, core_y, _reg_addr("FPU_OUT_H"))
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
        # If the handle gives us no way to read reset state at all, refuse.
        if not self._handle_supports_reset_check(chip.tt_device):
            if self._safety_policy == "strict":
                if chip.chip_id not in self._warned_no_reset_check:
                    logger.warning(
                        "chip %d: handle has no reset-state read path; "
                        "safety_policy='strict' -> marking all Tensix cells BUSY_SKIPPED.",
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
                        "chip %d: handle has no reset-state read path; "
                        "safety_policy='best_effort' -> sampling anyway. "
                        "May corrupt running kernel perf counters.",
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
        """Sample without the reset-state gate. Only reached from best_effort."""
        try:
            cfg = FPU_OR_SFPU_INSTRN_COUNTER_SEL & 0xFFFF
            _noc_write32(tt_device, core_x, core_y, _reg_addr("FPU_MODE"), cfg)
            _noc_write32(tt_device, core_x, core_y, _reg_addr("FPU_START_STOP"), 1)
            if self._sample_interval_us > 0:
                time.sleep(self._sample_interval_us / 1_000_000.0)
            _noc_write32(tt_device, core_x, core_y, _reg_addr("FPU_START_STOP"), 0)
            cycles = _noc_read32(tt_device, core_x, core_y, _reg_addr("FPU_OUT_L"))
            count = _noc_read32(tt_device, core_x, core_y, _reg_addr("FPU_OUT_H"))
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

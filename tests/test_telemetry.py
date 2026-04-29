"""Telemetry source tests for full / profiler / live modes.

All hardware and ttnn interactions are mocked. These tests run without
real drivers installed.
"""

from __future__ import annotations

import logging
import sys
import types
from unittest.mock import MagicMock

import pytest

from tt_core_viewer.model import Arch, CellMetric, CellStatus, ChipSet, Topology

# ---------------------------------------------------------------------------
# Full mode
# ---------------------------------------------------------------------------


def test_full_mode_sample_paints_active_cells(mock_tt_umd_single_blackhole, fake_chipset_single):
    """Full mode now synthesizes a per-cell CellMetric from board telemetry
    so the grid renders with gradient colors. Prior V1 behavior returned [];
    that left cells uncolored ('--' in muted fg) and was a UX bug."""
    from tt_core_viewer.telemetry.full import FullTelemetrySource

    src = FullTelemetrySource()
    result = src.sample(fake_chipset_single)
    assert isinstance(result, dict)
    assert 0 in result
    for m in result[0]:
        assert 0.0 <= m.overall_pct <= 1.0


def test_full_mode_estimate_scan_linear(mock_tt_umd_single_blackhole, fake_chipset_single):
    from tt_core_viewer.telemetry.full import FullTelemetrySource

    src = FullTelemetrySource()
    assert src.estimate_scan_time_us(fake_chipset_single) > 0


def test_full_mode_not_invasive():
    from tt_core_viewer.telemetry.full import FullTelemetrySource

    src = FullTelemetrySource()
    assert src.is_invasive is False


# ---------------------------------------------------------------------------
# Profiler mode
# ---------------------------------------------------------------------------


def test_profiler_mode_raises_when_ttnn_missing(no_ttnn):
    """AC-12: ttnn not installed -> clean error."""
    from tt_core_viewer.telemetry.profiler import ProfilerTelemetrySource, TtnnNotInstalledError

    with pytest.raises(TtnnNotInstalledError) as exc:
        ProfilerTelemetrySource()
    assert "ttnn" in str(exc.value).lower()


def test_profiler_mode_sample_colors_cells(monkeypatch, fake_chipset_single):
    """AC-7: profiler mode maps per-core utilization and colors cells."""
    fake_ttnn = types.ModuleType("ttnn")

    class _PerfEntry:
        def __init__(self, device_id: int, duration_ns: int, core_count: int):
            self.device_id = device_id
            self.duration_ns = duration_ns
            self.core_count = core_count

    def _latest():
        return [_PerfEntry(device_id=0, duration_ns=10, core_count=5)]

    fake_ttnn.get_latest_programs_perf_data = _latest
    monkeypatch.setitem(sys.modules, "ttnn", fake_ttnn)

    from tt_core_viewer.telemetry.profiler import ProfilerTelemetrySource

    src = ProfilerTelemetrySource()
    out = src.sample(fake_chipset_single)
    # At least one active cell should have a metric set.
    populated = [c for row in fake_chipset_single.chips[0].grid.cells for c in row if c.metric is not None]
    assert len(populated) > 0
    assert 0 in out


def test_profiler_mode_handles_empty_data(monkeypatch, fake_chipset_single):
    """Graceful handling of empty/None profiler data."""
    fake_ttnn = types.ModuleType("ttnn")
    fake_ttnn.get_latest_programs_perf_data = lambda: None
    monkeypatch.setitem(sys.modules, "ttnn", fake_ttnn)

    from tt_core_viewer.telemetry.profiler import ProfilerTelemetrySource

    src = ProfilerTelemetrySource()
    out = src.sample(fake_chipset_single)
    # Should still map each chip key (cells default to overall_pct=0.0).
    assert 0 in out


# ---------------------------------------------------------------------------
# Live mode
# ---------------------------------------------------------------------------


def test_live_banner_constant():
    """AC-6: live mode must have an "INVASIVE SAMPLING ACTIVE" banner."""
    from tt_core_viewer.constants import LIVE_MODE_BANNER
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    assert LIVE_MODE_BANNER == "INVASIVE SAMPLING ACTIVE"
    src = LiveTelemetrySource()
    assert src.banner == LIVE_MODE_BANNER
    assert src.is_invasive is True


def test_live_samples_idle_cores(fake_chipset_single):
    """Idle (in-reset) cores produce a CellMetric."""
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    chip = fake_chipset_single.chips[0]
    chip.tt_device.get_risc_reset_state = MagicMock(return_value=0x47800)  # all RISCs in reset
    chip.tt_device.noc_read32 = MagicMock(side_effect=lambda cx, cy, addr: 200 if (addr & 0xFF) == 0x20 else 100)

    src = LiveTelemetrySource(sample_interval_us=0)
    out = src.sample(fake_chipset_single)

    metrics = out[chip.chip_id]
    assert len(metrics) > 0
    for m in metrics:
        assert 0.0 <= m.overall_pct <= 1.0


def test_live_busy_skipped_recovers_when_core_becomes_idle(fake_chipset_single):
    """Regression: a cell flipped to BUSY_SKIPPED on tick N must be re-checked
    on tick N+1 and restored to ACTIVE once the core returns to reset.

    Without this, the display latches to magenta forever after a single busy
    tick, which is the validation finding M1.
    """
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    chip = fake_chipset_single.chips[0]
    chip.tt_device.noc_write32 = MagicMock()
    chip.tt_device.noc_read32 = MagicMock(side_effect=lambda cx, cy, addr: 100 if (addr & 0xFF) == 0x24 else 200)

    # Tick 1: core is busy -> expect BUSY_SKIPPED.
    chip.tt_device.get_risc_reset_state = MagicMock(return_value=0)
    src = LiveTelemetrySource(sample_interval_us=0)
    src.sample(fake_chipset_single)
    busy = [c for row in chip.grid.cells for c in row if c.status == CellStatus.BUSY_SKIPPED]
    assert len(busy) > 0, "tick 1 should have flipped active cells to BUSY_SKIPPED"

    # Tick 2: core is now in reset -> expect BUSY_SKIPPED cells to recover to ACTIVE.
    chip.tt_device.get_risc_reset_state = MagicMock(return_value=0x47800)  # all RISCs in reset
    out = src.sample(fake_chipset_single)
    recovered = [c for row in chip.grid.cells for c in row if c.status == CellStatus.ACTIVE and c.metric is not None]
    assert len(recovered) > 0, "tick 2 should have restored BUSY_SKIPPED cells to ACTIVE with metrics"
    assert len(out[chip.chip_id]) > 0


def test_live_skips_active_cores(fake_chipset_single):
    """AC-16: live mode must mark busy cores BUSY_SKIPPED (magenta) and not sample them.

    Specifically, if `get_risc_reset_state` indicates the core is NOT in reset,
    the telemetry source must NOT call `noc_write32`/`noc_read32` (which would
    corrupt the kernel's perf-counter sync state), and it MUST flip the cell
    status to CellStatus.BUSY_SKIPPED.
    """
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    chip = fake_chipset_single.chips[0]
    # Mark the cores as running a kernel -- NOT in reset.
    chip.tt_device.get_risc_reset_state = MagicMock(return_value=0)
    chip.tt_device.noc_write32 = MagicMock()
    chip.tt_device.noc_read32 = MagicMock(return_value=0)

    src = LiveTelemetrySource()
    src.sample(fake_chipset_single)

    # Every previously-ACTIVE cell must now be BUSY_SKIPPED, and no writes/reads
    # may have been issued on those cores.
    busy_cells = [c for row in chip.grid.cells for c in row if c.status == CellStatus.BUSY_SKIPPED]
    assert len(busy_cells) > 0, "expected at least one BUSY_SKIPPED cell"
    assert chip.tt_device.noc_write32.call_count == 0, (
        "live mode must not write registers on a core that is running a kernel"
    )
    assert chip.tt_device.noc_read32.call_count == 0, (
        "live mode must not read perf registers on a core that is running a kernel"
    )


def test_feasibility_warning(caplog, fake_chipset_single):
    """AC-17: when scan time exceeds the refresh budget, a warning is logged."""
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    src = LiveTelemetrySource()
    # Refresh interval 1 microsecond -- impossibly tight; must warn.
    with caplog.at_level(logging.WARNING, logger="tt_core_viewer"):
        feasible = src.check_feasibility(fake_chipset_single, refresh_rate_s=1e-6)
    assert feasible is False
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings, "expected a WARNING log record for scan budget overrun"
    msg = warnings[0].getMessage()
    assert "refresh-rate" in msg or "scan time" in msg
    assert "degrade" in msg or "Hz" in msg


def test_feasibility_ok_when_budget_large(fake_chipset_single):
    """Plenty of refresh budget -> feasibility passes (no warning)."""
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    src = LiveTelemetrySource()
    assert src.check_feasibility(fake_chipset_single, refresh_rate_s=10.0) is True


def test_live_estimate_scan_time_scales_with_cores(fake_chipset_single):
    """AC-17 estimate formula: chip_count * core_count * 5 * 3."""
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    src = LiveTelemetrySource()
    active_count = sum(
        1
        for chip in fake_chipset_single.chips
        for row in chip.grid.cells
        for c in row
        if c.status in (CellStatus.ACTIVE, CellStatus.BUSY_SKIPPED)
    )
    assert src.estimate_scan_time_us(fake_chipset_single) == float(active_count * 15)


def test_live_sample_multi_chip(mock_tt_umd_dual_p300):
    """AC-14: live mode samples cores on ALL detected chips, not just the first."""
    from tt_core_viewer.model import Cell, Chip, Grid, TensixCore

    # Build a 4-chip ChipSet with a small active region each.
    chips = []
    for i in range(4):
        grid = Grid.empty(rows=12, cols=17)
        for y in range(2):
            for x in range(2):
                grid.cells[y][x] = Cell(
                    row=y,
                    col=x,
                    core=TensixCore(logical_coord=(x, y), noc0_coord=(x, y), translated_coord=(x, y)),
                    status=CellStatus.ACTIVE,
                )
        tt_device = MagicMock()
        tt_device.get_risc_reset_state = MagicMock(return_value=0x47800)  # all RISCs in reset
        tt_device.noc_write32 = MagicMock()
        tt_device.noc_read32 = MagicMock(return_value=50)
        chips.append(
            Chip(
                chip_id=i,
                board_type="p300",
                arch=Arch.BLACKHOLE,
                pci_bdf=f"0000:00:{i:02d}.0",
                tt_device=tt_device,
                soc_descriptor=None,
                grid=grid,
            )
        )
    chipset = ChipSet(topology=Topology.DUAL_P300, chips=chips, arch=Arch.BLACKHOLE)

    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    src = LiveTelemetrySource(sample_interval_us=0)
    out = src.sample(chipset)
    assert set(out.keys()) == {0, 1, 2, 3}
    for chip_id, metrics in out.items():
        assert len(metrics) > 0, f"expected metrics for chip {chip_id}"


def test_live_core_is_in_reset_helper():
    """Internal helper must decode the soft-reset register correctly.

    The relevant bits are BRISC|TRISC0|TRISC1|TRISC2|NCRISC = 0x47800; all
    five must be set to consider the Tensix idle. 0xffffffff (NOC-bus garbage
    when the core is unreachable) must NOT count as in-reset.
    """
    from tt_core_viewer.telemetry.live import _core_is_in_reset

    assert _core_is_in_reset(0x47800) is True            # all RISCs in reset
    assert _core_is_in_reset(0x47800 | 0x80000000) is True  # also includes STAGGERED bit
    assert _core_is_in_reset(0) is False                  # nothing in reset
    assert _core_is_in_reset(0x47000) is False            # NCRISC bit clear -> not idle
    assert _core_is_in_reset(0xFFFFFFFF) is False         # unreachable sentinel
    assert _core_is_in_reset(True) is True
    assert _core_is_in_reset(False) is False
    assert _core_is_in_reset(None) is False
    assert _core_is_in_reset(False) is False
    assert _core_is_in_reset(None) is False


def test_cellmetric_defaults():
    m = CellMetric(overall_pct=0.25)
    assert m.overall_pct == 0.25
    assert m.fpu_pct is None
    assert m.sfpu_pct is None
    assert m.sram_pct is None

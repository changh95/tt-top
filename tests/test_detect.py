"""Chip detection tests.

All hardware libs are mocked via conftest fixtures. No real `tt_umd` or
`pyluwen` is required to execute these tests.
"""

from __future__ import annotations

import importlib

import pytest

from tt_core_viewer import detect
from tt_core_viewer.model import Arch, Topology


def _fresh_detect():
    """Return a fresh import of the detect module so monkeypatched
    modules take effect (detect caches nothing but callers might).
    """
    return importlib.reload(detect)


def test_detect_single_p150a(mock_tt_umd_single_blackhole):
    cs = detect.detect_chipset(arch_filter=None)
    assert cs.topology == Topology.SINGLE_P150A
    assert cs.arch == Arch.BLACKHOLE
    assert len(cs.chips) == 1
    assert cs.chips[0].board_type == "p150a"


def test_detect_dual_p300(mock_tt_umd_dual_p300):
    cs = detect.detect_chipset(arch_filter=None)
    assert cs.topology == Topology.DUAL_P300
    assert len(cs.chips) == 4
    assert all(c.board_type == "p300" for c in cs.chips)


def test_detect_octo(mock_tt_umd_octo):
    cs = detect.detect_chipset(arch_filter=None)
    assert cs.topology == Topology.OCTO_P150A
    assert len(cs.chips) == 8


def test_detect_arch_filter_match(mock_tt_umd_single_blackhole):
    cs = detect.detect_chipset(arch_filter="blackhole")
    assert cs.arch == Arch.BLACKHOLE


def test_detect_arch_mismatch_raises(mock_tt_umd_single_blackhole):
    """AC-11: --arch blackhole with a Wormhole device exits with a clear error."""
    with pytest.raises(detect.ArchMismatchError) as exc:
        detect.detect_chipset(arch_filter="wormhole")
    msg = str(exc.value)
    assert "wormhole" in msg.lower() or "BLACKHOLE" in msg


def test_detect_no_tt_umd_raises(no_tt_umd):
    """Unit tests run without hardware (AC-15)."""
    with pytest.raises(detect.NoDevicesFoundError):
        detect.detect_chipset(arch_filter=None)


def test_validate_arch_guard_accepts_blackhole():
    detect.validate_arch_guard(Arch.BLACKHOLE)  # should not raise


def test_validate_arch_guard_accepts_wormhole():
    detect.validate_arch_guard(Arch.WORMHOLE)  # should not raise


def test_validate_arch_guard_rejects_unknown(monkeypatch):
    """AC-20: live mode must refuse an arch whose debug register base we don't know."""
    import enum

    class FakeArch(enum.Enum):
        QUASAR = "QUASAR"

    with pytest.raises(detect.UnsupportedArchError) as exc:
        detect.validate_arch_guard(FakeArch.QUASAR)  # type: ignore[arg-type]
    assert "QUASAR" in str(exc.value)


def test_classify_topology_rejects_unknown_count(mock_tt_umd_single_blackhole):
    from tt_core_viewer.model import Chip, Grid

    chips = [
        Chip(
            chip_id=i,
            board_type="p150a",
            arch=Arch.BLACKHOLE,
            pci_bdf=f"0000:00:{i:02d}.0",
            grid=Grid.empty(12, 17),
        )
        for i in range(3)  # not 1, 4, or 8 -- unsupported
    ]
    with pytest.raises(detect.UnsupportedTopologyError):
        detect.classify_topology(chips)


def test_unknown_board_type_triggers_unsupported(monkeypatch, mock_tt_umd_single_blackhole):
    """If `get_board_type` returns something unknown and pyluwen isn't available,
    we must raise UnsupportedTopologyError (not silently render).
    """
    import sys

    # Override board_type on the fake TTDevice.
    mod = sys.modules["tt_umd"]
    original = mod.TTDevice.get_board_type

    def _weird(self):
        return "zzz-alien-board"

    monkeypatch.setattr(mod.TTDevice, "get_board_type", _weird)
    # Ensure pyluwen import fails so fallback returns None.
    monkeypatch.setitem(sys.modules, "pyluwen", None)

    try:
        with pytest.raises(detect.UnsupportedTopologyError):
            detect.detect_chipset(arch_filter=None)
    finally:
        monkeypatch.setattr(mod.TTDevice, "get_board_type", original)


def test_normalize_board_type_variants():
    assert detect._normalize_board_type("P150A") == "p150a"
    assert detect._normalize_board_type("p150b") == "p150a"
    assert detect._normalize_board_type("p300a") == "p300"
    assert detect._normalize_board_type("unknown") is None
    assert detect._normalize_board_type("") is None


def test_arch_from_raw():
    assert detect._arch_from_raw("BLACKHOLE") == Arch.BLACKHOLE
    assert detect._arch_from_raw("wormhole_b0") == Arch.WORMHOLE
    with pytest.raises(detect.UnsupportedArchError):
        detect._arch_from_raw("quasar")


# ---------------------------------------------------------------------------
# Pyluwen-first path
# ---------------------------------------------------------------------------


def test_detect_via_pyluwen_dual_p300(mock_pyluwen_dual_p300):
    """Pyluwen-first path classifies 4 chips with 2 distinct board_ids as DUAL_P300.

    Grid has 140 ACTIVE Tensix cells and the remaining 64 cells are classified
    as ARC (1) + PCIE (2) + DRAM (24: cols 0 & 9, 12 rows each) + ROUTER (37).
    soc_descriptor is None on every chip.
    """
    from tt_core_viewer.model import CellStatus

    cs = detect.detect_chipset(arch_filter=None)
    assert cs.topology == Topology.DUAL_P300
    assert cs.arch == Arch.BLACKHOLE
    assert len(cs.chips) == 4
    assert all(c.board_type == "p300" for c in cs.chips)
    assert all(c.soc_descriptor is None for c in cs.chips)

    for chip in cs.chips:
        counts: dict[CellStatus, int] = {}
        for row in chip.grid.cells:
            for cell in row:
                counts[cell.status] = counts.get(cell.status, 0) + 1
        assert counts.get(CellStatus.ACTIVE, 0) == 140, (
            f"chip {chip.chip_id}: expected 140 ACTIVE, got {counts}"
        )
        assert counts.get(CellStatus.ARC, 0) == 1
        assert counts.get(CellStatus.PCIE, 0) == 2
        assert counts.get(CellStatus.DRAM, 0) == 24   # 2 cols x 12 rows
        # Every cell classified -> no NON_TENSIX cells remain.
        assert counts.get(CellStatus.NON_TENSIX, 0) == 0
        # Total accounts for all 17x12 = 204 cells.
        assert sum(counts.values()) == 204


def test_detect_via_pyluwen_single_p150a(mock_pyluwen_single_p150a):
    cs = detect.detect_chipset(arch_filter=None)
    assert cs.topology == Topology.SINGLE_P150A
    assert cs.arch == Arch.BLACKHOLE
    assert len(cs.chips) == 1
    assert cs.chips[0].board_type == "p150a"
    assert cs.chips[0].soc_descriptor is None


def test_build_static_tensix_grid_blackhole():
    from tt_core_viewer.model import CellStatus

    grid = detect._build_static_tensix_grid(Arch.BLACKHOLE)
    assert grid.rows == 12
    assert grid.cols == 17
    active = sum(
        1 for row in grid.cells for c in row if c.status == CellStatus.ACTIVE
    )
    assert active == 140
    # Tensix spot-check.
    assert grid.cells[2][1].status == CellStatus.ACTIVE
    # Infrastructure spot-checks from blackhole_140_arch.yaml:
    assert grid.cells[0][0].status == CellStatus.DRAM    # col 0 is all DRAM
    assert grid.cells[0][8].status == CellStatus.ARC     # ARC at (8, 0)
    assert grid.cells[0][2].status == CellStatus.PCIE    # PCIe at (2, 0)
    assert grid.cells[0][11].status == CellStatus.PCIE   # PCIe at (11, 0)
    assert grid.cells[2][9].status == CellStatus.DRAM    # col 9 is all DRAM
    assert grid.cells[2][8].status == CellStatus.ROUTER  # NoC router in col 8 below ARC
    assert grid.cells[0][1].status == CellStatus.ROUTER  # general router on row 0


def test_build_static_tensix_grid_wormhole():
    from tt_core_viewer.model import CellStatus

    grid = detect._build_static_tensix_grid(Arch.WORMHOLE)
    assert grid.rows == 12
    assert grid.cols == 10
    active = sum(
        1 for row in grid.cells for c in row if c.status == CellStatus.ACTIVE
    )
    assert active == 80  # 8 cols * 10 rows

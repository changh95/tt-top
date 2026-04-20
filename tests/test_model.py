"""Data model invariants."""

from __future__ import annotations

import pytest

from tt_core_viewer.model import (
    Arch,
    Cell,
    CellMetric,
    CellStatus,
    Chip,
    ChipSet,
    Grid,
    Mode,
    TensixCore,
    Topology,
)


def test_mode_values():
    assert Mode.FULL.value == "full"
    assert Mode.PROFILER.value == "profiler"
    assert Mode.LIVE.value == "live"


def test_topology_chip_counts():
    assert Topology.SINGLE_P150A.chip_count == 1
    assert Topology.DUAL_P300.chip_count == 4
    assert Topology.OCTO_P150A.chip_count == 8


def test_cellstatus_has_busy_skipped():
    assert CellStatus.BUSY_SKIPPED.value == "BUSY_SKIPPED"
    assert CellStatus.HARVESTED.value == "HARVESTED"
    assert CellStatus.ACTIVE.value == "ACTIVE"
    assert CellStatus.NON_TENSIX.value == "NON_TENSIX"


def test_cellmetric_sram_pct_defaults_none():
    m = CellMetric(overall_pct=0.5)
    assert m.sram_pct is None


def test_grid_empty_builds_correct_shape():
    g = Grid.empty(rows=12, cols=17)
    assert g.rows == 12
    assert g.cols == 17
    assert len(g.cells) == 12
    assert len(g.cells[0]) == 17
    assert all(c.status == CellStatus.NON_TENSIX for row in g.cells for c in row)


def test_chipset_rejects_wrong_chip_count():
    chip = Chip(
        chip_id=0,
        board_type="p150a",
        arch=Arch.BLACKHOLE,
        pci_bdf="0000:00:00.0",
        grid=Grid.empty(rows=12, cols=17),
    )
    with pytest.raises(ValueError):
        ChipSet(
            topology=Topology.DUAL_P300,  # expects 4
            chips=[chip],
            arch=Arch.BLACKHOLE,
        )


def test_chipset_rejects_mixed_arch():
    a = Chip(chip_id=0, board_type="p150a", arch=Arch.BLACKHOLE, pci_bdf="x", grid=Grid.empty(1, 1))
    b = Chip(chip_id=1, board_type="p150a", arch=Arch.WORMHOLE, pci_bdf="y", grid=Grid.empty(1, 1))
    with pytest.raises(ValueError):
        # topology DUAL_P300 expects 4 -- so pad with 2 more of A then mix
        chips = [a, a, a, b]
        ChipSet(topology=Topology.DUAL_P300, chips=chips, arch=Arch.BLACKHOLE)


def test_tensix_core_coord_bundle():
    c = TensixCore(logical_coord=(1, 2), noc0_coord=(3, 4), translated_coord=(5, 6))
    assert c.logical_coord == (1, 2)
    assert c.noc0_coord == (3, 4)
    assert c.translated_coord == (5, 6)


def test_cell_construct():
    c = Cell(row=0, col=0, status=CellStatus.ACTIVE)
    assert c.metric is None
    assert c.core is None

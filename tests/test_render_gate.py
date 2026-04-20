"""Render-gate tests: terminal size thresholds + degradation."""

from __future__ import annotations

from tt_core_viewer.layout import render_gate as rg
from tt_core_viewer.model import Arch, Chip, ChipSet, Grid, Topology


def _make_chipset(topology: Topology, arch: Arch = Arch.BLACKHOLE) -> ChipSet:
    chips = []
    for i in range(topology.chip_count):
        chips.append(
            Chip(
                chip_id=i,
                board_type="p150a" if topology != Topology.DUAL_P300 else "p300",
                arch=arch,
                pci_bdf=f"0000:00:{i:02d}.0",
                grid=Grid.empty(rows=12, cols=17 if arch == Arch.BLACKHOLE else 10),
            )
        )
    return ChipSet(topology=topology, chips=chips, arch=arch)


def test_single_blackhole_fits_reasonable_terminal():
    cs = _make_chipset(Topology.SINGLE_P150A)
    result = rg.check(cs, terminal_cols=200, terminal_rows=40)
    assert result.passed is True


def test_tiny_terminal_fails():
    cs = _make_chipset(Topology.SINGLE_P150A)
    result = rg.check(cs, terminal_cols=10, terminal_rows=10)
    assert result.passed is False
    assert result.message is not None
    assert "too small" in result.message.lower()


def test_degrade_to_1char_when_2char_tight():
    cs = _make_chipset(Topology.OCTO_P150A)
    needed_2 = rg.required_cols(cs, cell_width=2)
    needed_1 = rg.required_cols(cs, cell_width=1)
    # Give a terminal width between the two
    mid = (needed_1 + needed_2) // 2
    result = rg.check(cs, terminal_cols=mid, terminal_rows=40)
    assert result.passed is True
    assert result.cell_width == 1


def test_too_few_rows_fails_even_if_wide():
    cs = _make_chipset(Topology.SINGLE_P150A)
    result = rg.check(cs, terminal_cols=500, terminal_rows=5)
    assert result.passed is False


def test_required_cols_scales_with_chip_count():
    cs1 = _make_chipset(Topology.SINGLE_P150A)
    cs8 = _make_chipset(Topology.OCTO_P150A)
    assert rg.required_cols(cs8, cell_width=2) > rg.required_cols(cs1, cell_width=2)

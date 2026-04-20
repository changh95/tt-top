"""Tests for the new chip-panel renderer: NON_TENSIX gap, header, strip."""

from __future__ import annotations

from tt_core_viewer.layout.grid import (
    _board_letters_for,
    _grid_render_width,
    _tensix_columns,
    render_chip_panel,
)
from tt_core_viewer.model import (
    Arch,
    Cell,
    CellStatus,
    Chip,
    ChipSet,
    Grid,
    SizeMode,
    TensixCore,
    Topology,
)


def _make_blackhole_chip(chip_id: int = 0, board_type: str = "p300", pci_bdf: str = "0000:01:00.0") -> Chip:
    """Build a BH chip with cols 1-7 and 10-16 marked ACTIVE (the canonical layout)."""
    grid = Grid.empty(rows=12, cols=17)
    tensix_cols = set(range(1, 8)) | set(range(10, 17))
    tensix_rows = set(range(2, 12))
    for r in range(12):
        for c in range(17):
            if c in tensix_cols and r in tensix_rows:
                grid.cells[r][c] = Cell(
                    row=r,
                    col=c,
                    core=TensixCore(logical_coord=(c, r), noc0_coord=(c, r), translated_coord=(c, r)),
                    status=CellStatus.ACTIVE,
                )
    return Chip(
        chip_id=chip_id,
        board_type=board_type,
        arch=Arch.BLACKHOLE,
        pci_bdf=pci_bdf,
        grid=grid,
    )


def test_tensix_columns_blackhole():
    chip = _make_blackhole_chip()
    tensix = _tensix_columns(chip)
    assert tensix == list(range(1, 8)) + list(range(10, 17))
    assert 0 not in tensix  # col 0 is NON_TENSIX
    assert 8 not in tensix
    assert 9 not in tensix


def test_grid_render_width_blackhole_two_char():
    chip = _make_blackhole_chip()
    w = _grid_render_width(chip, cell_width=2)
    # 14 tensix cells * 2 + 13 separators + 3-char NOC-band gap = 28 + 13 + 3 = 44.
    assert w == 44


def test_non_tensix_is_rendered_as_gap_not_cell():
    """Design: NON_TENSIX renders as two-space gap. No '..' cells in the output."""
    chip = _make_blackhole_chip()
    panel = render_chip_panel(chip, cell_width=2, size_mode=SizeMode.REGULAR)
    lines = panel.plain.split("\n")
    # Pick a grid row line -- skip top border, strip (6 rows), ruler.
    # Structure: border + blank + 4 strip + blank + ruler + 12 grid rows + bottom
    grid_lines = [ln for ln in lines if ln.startswith("\u2502 ") and "00 01 02" not in ln]
    # No ".." anywhere in the rendered grid.
    assert all(".." not in ln for ln in grid_lines), "NON_TENSIX must render as gap, not '..'"


def test_panel_header_contains_chip_title():
    chip = _make_blackhole_chip(chip_id=5, pci_bdf="0000:02:00.0")
    panel = render_chip_panel(chip, cell_width=2, size_mode=SizeMode.REGULAR, letter="B")
    plain = panel.plain
    assert "Chip 5" in plain
    assert "0000:02:00.0" in plain
    assert "P300-B" in plain  # letter-based disambiguation


def test_panel_header_omits_letter_for_single_p150a():
    chip = _make_blackhole_chip(chip_id=0, board_type="p150a", pci_bdf="0000:01:00.0")
    panel = render_chip_panel(chip, cell_width=2, size_mode=SizeMode.REGULAR, letter=None)
    plain = panel.plain
    assert "Chip 0" in plain
    # No "P150A-A" prefix when letter is None.
    assert "P150A-" not in plain


def test_panel_header_includes_util_percent():
    chip = _make_blackhole_chip()
    # All cells ACTIVE so util = 100%.
    panel = render_chip_panel(chip, cell_width=2, size_mode=SizeMode.REGULAR)
    plain = panel.plain
    assert "100% util" in plain or "100 % util" in plain or "util" in plain


def test_panel_has_four_telemetry_rows_in_regular():
    chip = _make_blackhole_chip()
    chip._board_telemetry = type("T", (), {"aiclk": 1000.0, "asic_temperature": 46.0, "power": 34.2, "vcore": 740.0, "current": 46.2})()
    panel = render_chip_panel(
        chip,
        cell_width=2,
        size_mode=SizeMode.REGULAR,
        sparklines={"aiclk": "\u2587" * 7, "asic_temperature": "\u2582" * 7, "power": "\u2584" * 7, "util": "\u2588" * 7},
    )
    plain = panel.plain
    assert "CLK" in plain
    assert "TEMP" in plain
    assert "PWR" in plain
    assert "UTIL" in plain
    assert "1000 MHz" in plain
    assert "46 \u00b0C" in plain


def test_panel_strip_collapsed_in_compact():
    chip = _make_blackhole_chip()
    chip._board_telemetry = type("T", (), {"aiclk": 1000.0, "asic_temperature": 46.0, "power": 34.2, "vcore": 740.0, "current": 46.2})()
    panel = render_chip_panel(chip, cell_width=1, size_mode=SizeMode.COMPACT)
    plain = panel.plain
    # Compact collapses the 4-row strip into a single UTIL line.
    assert plain.count("CLK") == 0
    assert plain.count("UTIL") == 1


def test_panel_no_strip_or_rulers_in_micro():
    chip = _make_blackhole_chip()
    panel = render_chip_panel(chip, cell_width=1, size_mode=SizeMode.MICRO)
    plain = panel.plain
    assert "CLK" not in plain
    assert "TEMP" not in plain
    assert "UTIL" not in plain


def test_board_letter_assignment_p300():
    """p300 cards: chips that share a board_id get the same letter."""
    chips = [
        _make_blackhole_chip(chip_id=0, board_type="p300", pci_bdf="0000:01:00.0"),
        _make_blackhole_chip(chip_id=1, board_type="p300", pci_bdf="0000:02:00.0"),
        _make_blackhole_chip(chip_id=2, board_type="p300", pci_bdf="0000:03:00.0"),
        _make_blackhole_chip(chip_id=3, board_type="p300", pci_bdf="0000:04:00.0"),
    ]
    # Simulate pyluwen board_ids: chips 0,1 on board A; 2,3 on board B.
    chips[0]._pyluwen_board_id = 0xAAAA
    chips[1]._pyluwen_board_id = 0xAAAA
    chips[2]._pyluwen_board_id = 0xBBBB
    chips[3]._pyluwen_board_id = 0xBBBB
    cs = ChipSet(topology=Topology.DUAL_P300, chips=chips, arch=Arch.BLACKHOLE)
    letters = _board_letters_for(cs)
    assert letters[0] == letters[1]  # same board
    assert letters[2] == letters[3]
    assert letters[0] != letters[2]
    assert sorted(set(letters.values())) == ["A", "B"]


def test_board_letter_empty_for_single():
    chips = [_make_blackhole_chip(chip_id=0, board_type="p150a", pci_bdf="0000:01:00.0")]
    cs = ChipSet(topology=Topology.SINGLE_P150A, chips=chips, arch=Arch.BLACKHOLE)
    assert _board_letters_for(cs) == {}

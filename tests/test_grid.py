"""Grid widget rendering tests (via render helpers)."""

from __future__ import annotations

from tt_core_viewer.layout.grid import render_cell, render_chip_grid
from tt_core_viewer.model import Cell, CellMetric, CellStatus, TensixCore


def _active_cell(pct: float) -> Cell:
    return Cell(
        row=0,
        col=0,
        core=TensixCore((0, 0), (0, 0), (0, 0)),
        status=CellStatus.ACTIVE,
        metric=CellMetric(overall_pct=pct),
    )


# Intensity-progressive cell glyphs (design update).
LIGHT2, MEDLIGHT2, MEDIUM2, FULL2 = "\u2591\u2591", "\u2592\u2592", "\u2593\u2593", "\u2588\u2588"
LIGHT1, MEDLIGHT1, MEDIUM1, FULL1 = "\u2591", "\u2592", "\u2593", "\u2588"


def test_render_cell_harvested_two_char():
    # HARVESTED: visually distinct crossed-out glyph (╳╳), not a shade block.
    c = Cell(row=0, col=0, status=CellStatus.HARVESTED)
    t = render_cell(c, cell_width=2)
    assert t.plain == "\u2573\u2573"


def test_render_cell_busy_skipped_two_char():
    c = Cell(row=0, col=0, status=CellStatus.BUSY_SKIPPED)
    t = render_cell(c, cell_width=2)
    assert t.plain == "??"


def test_render_cell_non_tensix():
    c = Cell(row=0, col=0, status=CellStatus.NON_TENSIX)
    t = render_cell(c, cell_width=2)
    # render_cell keeps ".." as a legibility signal in isolation; the per-row
    # renderer substitutes spaces (see _render_cell_for_grid).
    assert t.plain == ".."


def test_render_cell_active_is_solid_block():
    """All ACTIVE cells render as a solid full block -- color carries util,
    not density. Monotone boxes match the HTML mockup aesthetic."""
    for pct in (0.0, 0.05, 0.18, 0.32, 0.48, 0.63, 0.78, 0.95, 1.0):
        t = render_cell(_active_cell(pct), cell_width=2)
        assert t.plain == FULL2, f"pct {pct}: got {t.plain!r}"


def test_render_cell_active_color_varies_smoothly():
    """Color interpolates smoothly across the gradient -- adjacent pct values
    produce distinct colors (no more 7-bucket stepping)."""
    from tt_core_viewer.layout.color import gradient_hex
    # Sample 20 distinct utilization levels; each should map to a unique hex.
    colors = {gradient_hex(pct / 19.0) for pct in range(20)}
    assert len(colors) >= 15, f"expected >=15 distinct colors across the ramp, got {len(colors)}"


def test_render_cell_one_char_degradation():
    c = _active_cell(0.80)
    t = render_cell(c, cell_width=1)
    assert len(t.plain) == 1
    # 1-char mode is also solid block.
    assert t.plain == FULL1


def test_render_chip_grid_contains_header(fake_chip_blackhole):
    t = render_chip_grid(fake_chip_blackhole, cell_width=2)
    assert "Chip" in t.plain
    assert "BLACKHOLE" in t.plain


def test_render_chip_grid_has_correct_row_count(fake_chip_blackhole):
    t = render_chip_grid(fake_chip_blackhole, cell_width=2)
    # header + 12 rows (plus trailing newline)
    lines = [ln for ln in t.plain.split("\n") if ln != ""]
    assert len(lines) == 13  # 1 header + 12 rows

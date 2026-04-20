"""SizeMode selection + actionable gate tests (design §7.2, §4.2)."""

from __future__ import annotations

from tt_core_viewer.layout import render_gate as rg
from tt_core_viewer.model import Arch, Chip, ChipSet, Grid, SizeMode, Topology


def _chipset(topology: Topology, arch: Arch = Arch.BLACKHOLE) -> ChipSet:
    cols = 17 if arch == Arch.BLACKHOLE else 10
    chips = []
    for i in range(topology.chip_count):
        chips.append(
            Chip(
                chip_id=i,
                board_type="p300" if topology == Topology.DUAL_P300 else "p150a",
                arch=arch,
                pci_bdf=f"0000:00:{i:02d}.0",
                grid=Grid.empty(rows=12, cols=cols),
            )
        )
    return ChipSet(topology=topology, chips=chips, arch=arch)


def test_render_gate_constants_updated():
    """Brief: PER_CHIP_CHROME_COLS=4, INTER_CHIP_GAP_COLS=1."""
    assert rg.PER_CHIP_CHROME_COLS == 4
    assert rg.INTER_CHIP_GAP_COLS == 1


def test_dual_p300_regular_fits_at_240x40():
    cs = _chipset(Topology.DUAL_P300)
    result = rg.check(cs, 240, 40)
    assert result.passed
    assert result.size_mode == SizeMode.REGULAR
    assert result.cell_width == 2


def test_dual_p300_regular_min_under_212_cols():
    """Brief: DUAL_P300 REGULAR must compute to <= 212 cols at 2-char cells."""
    cs = _chipset(Topology.DUAL_P300)
    req = rg._cols_for_layout(cs, SizeMode.REGULAR, stack_two_rows=False)
    assert req <= 212, f"DUAL_P300 REGULAR needs {req} cols, target <= 212"


def test_dual_p300_compact_at_180x40():
    """180x40 is narrower than REGULAR but should fit COMPACT."""
    cs = _chipset(Topology.DUAL_P300)
    result = rg.check(cs, 180, 40)
    assert result.passed
    assert result.size_mode in (SizeMode.COMPACT, SizeMode.MICRO)


def test_dual_p300_gate_fails_at_120x20():
    """Actionable gate with shortfall info."""
    cs = _chipset(Topology.DUAL_P300)
    result = rg.check(cs, 120, 20)
    assert result.passed is False
    # Shortfall math
    assert result.short_cols > 0 or result.short_rows > 0
    assert result.required_cols >= 120 - 1 or result.short_cols > 0
    assert result.terminal_cols == 120
    assert result.terminal_rows == 20
    # Message includes topology + required + current dims.
    assert result.message is not None
    msg = result.message.lower()
    assert "dual_p300" in msg
    assert "120" in result.message
    assert "20" in result.message


def test_gate_prefers_regular_when_fits():
    cs = _chipset(Topology.SINGLE_P150A)
    result = rg.check(cs, 300, 50)
    assert result.size_mode == SizeMode.REGULAR


def test_gate_degrades_to_compact_then_micro():
    """As rows shrink, the gate should degrade from REGULAR to COMPACT to MICRO."""
    cs = _chipset(Topology.SINGLE_P150A)
    # REGULAR needs about 25 rows; COMPACT ~15; MICRO ~14.
    reg = rg.check(cs, 500, 30)
    comp = rg.check(cs, 500, 18)
    mic = rg.check(cs, 500, 14)
    assert reg.size_mode == SizeMode.REGULAR
    # At 18 rows we should land in COMPACT (or MICRO if even compact doesn't fit).
    assert comp.size_mode in (SizeMode.COMPACT, SizeMode.MICRO)
    assert mic.size_mode == SizeMode.MICRO or not mic.passed


def test_octo_p150a_stacks_to_two_rows():
    """At 8 chips, if single-row is too wide, gate tries 2 rows of 4."""
    cs = _chipset(Topology.OCTO_P150A)
    # Give enough rows for 2-row layout in MICRO mode but width for only 4 chips.
    micro_single = rg._cols_for_layout(cs, SizeMode.MICRO, stack_two_rows=False)
    micro_stacked = rg._cols_for_layout(cs, SizeMode.MICRO, stack_two_rows=True)
    assert micro_stacked < micro_single
    # Run the gate at a width between stacked and single.
    mid = (micro_stacked + micro_single) // 2
    result = rg.check(cs, mid, 60)  # lots of rows so MICRO stacked fits
    if result.passed:
        assert result.stack_two_rows is True


def test_forced_mode_smaller_is_respected():
    cs = _chipset(Topology.SINGLE_P150A)
    # Force MICRO even when REGULAR would fit.
    result = rg.check(cs, 500, 50, forced_mode=SizeMode.MICRO)
    assert result.size_mode == SizeMode.MICRO


def test_forced_mode_too_large_falls_back():
    cs = _chipset(Topology.DUAL_P300)
    # Force REGULAR but give a terminal that only fits COMPACT or smaller.
    result = rg.check(cs, 180, 40, forced_mode=SizeMode.REGULAR)
    # Should fall back to a smaller fitting mode, not REGULAR.
    if result.passed:
        assert result.size_mode != SizeMode.REGULAR


def test_gate_message_mentions_resize():
    cs = _chipset(Topology.SINGLE_P150A)
    result = rg.check(cs, 10, 10)
    assert not result.passed
    assert result.message is not None
    # Actionable copy mentions at least one remedy.
    assert "resize" in result.message.lower() or "tmux" in result.message.lower() or "zoom" in result.message.lower()


def test_gate_box_includes_required_fields():
    from rich.text import Text as RichText

    cs = _chipset(Topology.DUAL_P300)
    result = rg.check(cs, 120, 20)
    box = rg.render_gate_box(result, 120, 20, cs)
    # Either a Rich Text or a plain string (fallback).
    plain = box.plain if isinstance(box, RichText) else str(box)
    assert "terminal too small" in plain
    assert "DUAL_P300" in plain
    assert "120" in plain
    assert "20" in plain
    assert "required" in plain
    assert "shortfall" in plain
    assert "resize" in plain.lower() or "tmux" in plain.lower() or "zoom" in plain.lower()


def test_shortfall_clamps_to_zero_when_dim_ok():
    cs = _chipset(Topology.DUAL_P300)
    # Wide enough for MICRO width, not tall enough.
    req_c_micro = rg._cols_for_layout(cs, SizeMode.MICRO, False)
    result = rg.check(cs, req_c_micro + 50, 5)
    assert result.short_cols == 0
    assert result.short_rows > 0

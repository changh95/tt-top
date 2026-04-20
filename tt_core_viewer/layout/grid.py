"""Textual widgets for the per-chip grid display.

Widgets lazy-import Textual so unit tests without Textual can still import
this module's rendering helpers.

Design §2.2, §3.2, §3.3 -- per-chip panel with a 4-row telemetry strip, a
column ruler, and the cell grid with row labels. SizeMode.COMPACT/MICRO
collapse the strip and/or drop the rulers.
"""

from __future__ import annotations

from tt_core_viewer.constants import GRID_SIZES
from tt_core_viewer.layout.color import (
    ACCENT,
    BUSY_SKIPPED_HEX,
    CHROME,
    ERR,
    FG,
    FG_DIM,
    FG_MUTED,
    FG_SOFT,
    HARVESTED_HEX,
    OK,
    WARN,
    gradient_hex,
    status_color,
    temp_hex,
    utilization_color,
)
from tt_core_viewer.model import Cell, CellStatus, Chip, ChipSet, SizeMode, Topology

try:
    from rich.text import Text
    from textual.containers import Horizontal, Vertical
    from textual.widget import Widget
    _TEXTUAL_AVAILABLE = True
except ImportError:  # pragma: no cover - textual is a declared dep
    _TEXTUAL_AVAILABLE = False
    Text = None  # type: ignore
    Widget = object  # type: ignore
    Horizontal = object  # type: ignore
    Vertical = object  # type: ignore


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def _infra_override_style(chip: Chip | None, status: CellStatus):
    """Derive an infra cell's color from live board telemetry, or None."""
    if chip is None:
        return None
    tlm = getattr(chip, "_board_telemetry", None)
    if tlm is None:
        return None
    try:
        from rich.style import Style
    except ImportError:  # pragma: no cover
        Style = None  # type: ignore
    if Style is None:
        return None
    if status == CellStatus.DRAM:
        temp = getattr(tlm, "gddr_max_temp", None)
        if temp is not None:
            return Style(color=temp_hex(temp), bold=True)
    elif status == CellStatus.ARC:
        healths = getattr(tlm, "arc_healths", None)
        if healths:
            # Convention: 0 means healthy/heart-beating, non-zero == stuck.
            alive = all(h == 0 for h in healths)
            return Style(color=(OK if alive else ERR), bold=True)
    elif status == CellStatus.PCIE:
        ok = getattr(tlm, "pcie_status_ok", None)
        if ok is not None:
            return Style(color=(OK if ok else ERR), bold=True)
    return None


def render_cell(cell: Cell, cell_width: int = 2, chip: Chip | None = None) -> Text:
    """Render a single Cell to a Rich Text object (color-coded).

    * NON_TENSIX: renders as spaces (a gap, not a cell) per design §3.3.
    * HARVESTED: grey block with strikethrough.
    * BUSY_SKIPPED: magenta block.
    * ACTIVE without metric: 2-digit pct placeholder/dash.
    * ACTIVE with metric: 2-digit % (2-char mode) or shaded block (1-char mode).

    In 2-char mode, test-visible glyphs remain the same as V1 (``XX``/``??``/
    ``..``) so behavioural tests around the grid continue to pass; colors
    are the new 7-step gradient / chrome tokens.
    """
    if Text is None:
        raise RuntimeError("rich.Text unavailable -- install rich")

    # Infrastructure cells use 2-letter labels (1-letter in compact mode) so
    # the function is readable at a glance: "AR" ARC, "PC" PCIe, "DR" DRAM,
    # "ET" ETH, ".." router.
    if cell.status == CellStatus.ARC:
        style = _infra_override_style(chip, CellStatus.ARC) or status_color(CellStatus.ARC)
        return Text("AR" if cell_width == 2 else "A", style=style)
    if cell.status == CellStatus.PCIE:
        style = _infra_override_style(chip, CellStatus.PCIE) or status_color(CellStatus.PCIE)
        return Text("PC" if cell_width == 2 else "P", style=style)
    if cell.status == CellStatus.DRAM:
        style = _infra_override_style(chip, CellStatus.DRAM) or status_color(CellStatus.DRAM)
        return Text("DR" if cell_width == 2 else "D", style=style)
    if cell.status == CellStatus.ETH:
        style = status_color(CellStatus.ETH)
        return Text("ET" if cell_width == 2 else "E", style=style)
    if cell.status == CellStatus.ROUTER:
        # NoC router tile: renders a dim mesh-junction glyph ("┼┼") so the
        # tile is visible as part of the chip layout without competing with
        # AR/PC/DR/ET labels that carry real signal.
        style = status_color(CellStatus.ROUTER)
        return Text("\u253c\u253c" if cell_width == 2 else "\u253c", style=style)
    if cell.status == CellStatus.HARVESTED:
        # `╳╳` (U+2573) visually reads as "disabled / out of service". We
        # deliberately do NOT reuse a shade-block glyph (░ ▒ ▓ █) here because
        # those belong to the utilization gradient -- mixing them made harvested
        # cells look like they were at a specific util level.
        style = status_color(CellStatus.HARVESTED)
        glyph = "\u2573\u2573" if cell_width == 2 else "\u2573"
        return Text(glyph, style=style)
    if cell.status == CellStatus.BUSY_SKIPPED:
        # Same reasoning for BUSY_SKIPPED (live-mode cores skipped for safety):
        # use a distinct glyph so they don't read as a gradient level. `??`
        # matches the "we don't know this value" semantic.
        style = status_color(CellStatus.BUSY_SKIPPED)
        glyph = "??" if cell_width == 2 else "?"
        return Text(glyph, style=style)
    if cell.status == CellStatus.NON_TENSIX:
        # Gap. Keep a ".." glyph at cell_width=2 only for the test render_cell
        # (which expects ".."); the per-row renderer below substitutes spaces.
        glyph = ".." if cell_width == 2 else "."
        return Text(glyph, style=FG_DIM)

    # ACTIVE
    if cell.metric is None:
        glyph = "--" if cell_width == 2 else "-"
        return Text(glyph, style=FG_MUTED)

    pct = max(0.0, min(1.0, cell.metric.overall_pct))
    style = utilization_color(pct)
    # Monotone solid block: color alone carries the utilization signal, now
    # with smooth RGB interpolation across the 7 gradient anchors (~256
    # effective levels) so a workload ramping up produces a continuous
    # color sweep rather than 7 discrete steps.
    glyph = "\u2588\u2588" if cell_width == 2 else "\u2588"
    return Text(glyph, style=style)


def _render_cell_for_grid(cell: Cell, cell_width: int, chip: Chip | None = None) -> Text:
    """Variant of render_cell used by the grid rows: NON_TENSIX is blank space."""
    if cell.status == CellStatus.NON_TENSIX:
        return Text(" " * cell_width)
    return render_cell(cell, cell_width=cell_width, chip=chip)


# ---------------------------------------------------------------------------
# Board letter assignment for p300 disambiguation
# ---------------------------------------------------------------------------


def _board_letters_for(chipset: ChipSet) -> dict[int, str]:
    """Assign A/B/... to each chip based on its board_id (stable ordering).

    For pyluwen-detected chips, `chip._pyluwen_board_id` is present. For others
    we fall back to `(board_type, pci_bdf)` pairs which give a stable ordering.
    SINGLE_P150A returns {} (no prefix needed).
    """
    if chipset.topology == Topology.SINGLE_P150A:
        return {}

    # Gather (chip_id, board_id) pairs.
    keyed: list[tuple[int, object]] = []
    for chip in chipset.chips:
        bid = getattr(chip, "_pyluwen_board_id", None)
        if bid is None:
            # Stable key per card: board_type + base of bdf (drop last two chars).
            bdf_prefix = chip.pci_bdf[:-3] if chip.pci_bdf else chip.pci_bdf
            bid = (chip.board_type, bdf_prefix)
        keyed.append((chip.chip_id, bid))

    # Assign A/B/C/... per unique board_id in insertion order.
    letters: dict[object, str] = {}
    for _cid, bid in keyed:
        if bid not in letters:
            letters[bid] = chr(ord("A") + len(letters))
    return {cid: letters[bid] for cid, bid in keyed}


# ---------------------------------------------------------------------------
# Chip panel rendering
# ---------------------------------------------------------------------------


def _chip_title(chip: Chip, letter: str | None) -> str:
    prefix = ""
    if letter is not None and letter != "":
        # "P300-A" / "P150A-A". Use upper-case board type token.
        prefix = f"{chip.board_type.upper()}-{letter} \u00b7 "
    return f"{prefix}Chip {chip.chip_id} \u00b7 {chip.pci_bdf}"


def _tensix_columns(chip: Chip) -> list[int]:
    """Return the list of Tensix column indices for this chip.

    NON_TENSIX cell columns are detected by scanning the grid for any row
    where at least one cell at that column is ACTIVE/HARVESTED/BUSY_SKIPPED.
    Columns with only NON_TENSIX cells become gaps.
    """
    cols = chip.grid.cols
    tensix: list[int] = []
    for c in range(cols):
        has_tensix = any(
            chip.grid.cells[r][c].status != CellStatus.NON_TENSIX
            for r in range(chip.grid.rows)
        )
        if has_tensix:
            tensix.append(c)
    return tensix


def _tensix_rows(chip: Chip) -> list[int]:
    """Return row indices containing at least one Tensix cell.

    Rows where every cell is NON_TENSIX (e.g. ARC/PCIE bands at rows 0-1 on
    Blackhole) are dropped entirely so the rendered grid fits the physical
    Tensix layout.
    """
    rows = chip.grid.rows
    cols = chip.grid.cols
    tensix: list[int] = []
    for r in range(rows):
        if any(chip.grid.cells[r][c].status != CellStatus.NON_TENSIX for c in range(cols)):
            tensix.append(r)
    return tensix


def _grid_render_width(chip: Chip, cell_width: int) -> int:
    """Width (chars) of a rendered grid row.

    Tensix columns use ``cell_width`` + a 1-char separator; runs of NON_TENSIX
    columns collapse to a single 3-char gap at ``cell_width=2`` or 1-char at
    ``cell_width=1``.
    """
    tensix = _tensix_columns(chip)
    if not tensix:
        return 0
    # Count tensix cells + separators between adjacent tensix cells.
    n_tensix = len(tensix)
    w = n_tensix * cell_width + (n_tensix - 1)
    # For each gap run in the Tensix list, add a gap glyph width.
    gap_w = 3 if cell_width == 2 else 1
    last = tensix[0]
    for c in tensix[1:]:
        if c != last + 1:
            # Non-contiguous -- we had a gap.
            w += gap_w
        last = c
    return w


def _panel_width(chip: Chip, cell_width: int) -> int:
    """Inner width (chars) of the chip panel, excluding the outer ╭╮╰╯ borders.

    Budget = row-label prefix (3) + grid_width + trailing pad (1).
    The row label is 2 chars + a trailing space = 3 cols.
    """
    grid_w = _grid_render_width(chip, cell_width)
    return grid_w + 4  # 3-char row label + 1 trailing pad


def _top_border(chip: Chip, letter: str | None, util_pct: int, inner_w: int) -> Text:
    """Rounded top border. Total width = inner_w + 2 to match side/bottom borders.

    Rendered structure: "╭" + "─ " + title + " " + "─"*body_fill + " " + util_tag + " ─" + "╮"
    Char counts:         1  +  2  +  T   + 1 +    body_fill    + 1 +    U     +  2  + 1
    Total = 8 + T + U + body_fill. Set body_fill so total == inner_w + 2.
    """
    if Text is None:
        raise RuntimeError("rich.Text unavailable")
    title = _chip_title(chip, letter)
    util_tag = f"{util_pct}% util"
    target = inner_w + 2  # match side/bottom border rendered width
    FIXED = 8
    body_fill = target - len(title) - len(util_tag) - FIXED
    if body_fill < 1:
        # Title doesn't fit; truncate so the line doesn't wrap.
        max_title = target - len(util_tag) - FIXED - 1
        title = title[: max(0, max_title)]
        body_fill = max(1, target - len(title) - len(util_tag) - FIXED)
    txt = Text()
    txt.append("\u256d\u2500 ", style=CHROME)
    txt.append(title, style=FG)
    txt.append(" " + "\u2500" * body_fill + " ", style=CHROME)
    txt.append(util_tag, style=FG_SOFT)
    txt.append(" \u2500\u256e", style=CHROME)
    return txt


def _bottom_border(inner_w: int) -> Text:
    if Text is None:
        raise RuntimeError("rich.Text unavailable")
    txt = Text()
    txt.append("\u2570" + "\u2500" * inner_w + "\u256f", style=CHROME)
    return txt


def _side_border_line(inner: Text, inner_w: int) -> Text:
    """Wrap a body-line Text in side borders, padding to inner_w."""
    if Text is None:
        raise RuntimeError("rich.Text unavailable")
    pad = inner_w - len(inner.plain)
    if pad < 0:
        # Truncate from the right -- should only happen with mis-sized panels.
        inner = Text(inner.plain[:inner_w], style=inner.style)
    elif pad > 0:
        inner.append(" " * pad)
    out = Text()
    out.append("\u2502", style=CHROME)
    out.append_text(inner)
    out.append("\u2502", style=CHROME)
    return out


def _telemetry_row(
    label: str,
    value: str,
    sparkline: str,
    context: str,
    *,
    label_style: str | None = None,
    value_style: str | None = None,
    spark_style: str | None = None,
    ctx_style: str | None = None,
) -> Text:
    """Compose one telemetry row: label(4) · value(right 9) · spark(7) · context."""
    if Text is None:
        raise RuntimeError("rich.Text unavailable")
    out = Text()
    # One-space left padding inside the panel.
    out.append("  ")
    out.append(f"{label:<4}", style=label_style or FG_MUTED)
    out.append(" ")
    out.append(f"{value:>9}", style=value_style or FG)
    out.append("  ")
    out.append(f"{sparkline:<7}", style=spark_style or FG_SOFT)
    out.append("  ")
    out.append(context, style=ctx_style or FG_MUTED)
    return out


def _fmt_opt(val, fmt: str, fallback: str = "\u2014") -> str:
    """Format an optional number with `fmt`; return fallback on None."""
    if val is None:
        return fallback
    try:
        return fmt.format(val)
    except (TypeError, ValueError):
        return fallback


def _count_active_total(chip: Chip) -> tuple[int, int]:
    active = 0
    total = 0
    for row in chip.grid.cells:
        for c in row:
            if c.status == CellStatus.ACTIVE:
                active += 1
            if c.status in (CellStatus.ACTIVE, CellStatus.HARVESTED, CellStatus.BUSY_SKIPPED):
                total += 1
    return active, total


def render_chip_panel(
    chip: Chip,
    *,
    cell_width: int = 2,
    size_mode: SizeMode = SizeMode.REGULAR,
    letter: str | None = None,
    sparklines: dict[str, str] | None = None,
    util_pct: int | None = None,
) -> Text:
    """Render a complete chip panel (border + strip + rulers + grid + border).

    ``sparklines`` is an optional dict of metric-name -> rendered sparkline
    string (7 chars). When omitted, the strip renders blanks.
    """
    if Text is None:
        raise RuntimeError("rich.Text unavailable")

    sparklines = sparklines or {}
    cols, rows = GRID_SIZES[chip.arch.value]
    active, total = _count_active_total(chip)

    # Util% for the panel header: use the SAME value that paints the cells
    # (input_power / CHIP_POWER_BUDGET_W) so header and grid agree.
    if util_pct is None:
        from tt_core_viewer.telemetry.full import synthesize_chip_util
        util_pct = int(round(synthesize_chip_util(chip) * 100))

    inner_w = _panel_width(chip, cell_width)

    out = Text()
    out.append_text(_top_border(chip, letter, util_pct, inner_w))
    out.append("\n")

    # --- Telemetry strip ---
    from tt_core_viewer.constants import CHIP_POWER_BUDGET_W

    tlm = getattr(chip, "_board_telemetry", None)
    aiclk = getattr(tlm, "aiclk", None) if tlm else None
    temp = getattr(tlm, "asic_temperature", None) if tlm else None
    power = getattr(tlm, "power", None) if tlm else None
    # Display against the hardcoded per-chip spec TDP, not pyluwen's ambiguous
    # board_power_limit.
    power_budget = CHIP_POWER_BUDGET_W.get(chip.arch.value)
    asic_power = getattr(tlm, "asic_power", None) if tlm else None
    asic_power_limit = getattr(tlm, "asic_power_limit", None) if tlm else None
    vcore = getattr(tlm, "vcore", None) if tlm else None
    current = getattr(tlm, "current", None) if tlm else None

    if size_mode == SizeMode.REGULAR:
        # Sparklines intentionally dropped from the four metric rows (per
        # user feedback: bar-graph style was noise). Kept ring buffers in the
        # telemetry source so a future focus sidebar / detail view can use
        # them.
        # CLK
        clk_row = _telemetry_row("CLK", _fmt_opt(aiclk, "{:.0f} MHz"), "", "")
        out.append_text(_side_border_line(clk_row, inner_w))
        out.append("\n")
        # TEMP: heat-color the value by the current reading.
        temp_row = _telemetry_row(
            "TEMP",
            _fmt_opt(temp, "{:.0f} \u00b0C"),
            "",
            "",
            value_style=temp_hex(temp),
        )
        out.append_text(_side_border_line(temp_row, inner_w))
        out.append("\n")
        # PWR: per-chip power (input_power) against the hardcoded spec TDP
        # (300 W Blackhole / 160 W Wormhole). The ASIC-only subcap (tdp /
        # tdp_limit_max) and vcore appear in the context column.
        if power is not None and power_budget:
            pwr_val = f"{power:.0f}/{power_budget:.0f} W"
        else:
            pwr_val = _fmt_opt(power, "{:.1f} W")
        # Context: ASIC subcap (primary interesting detail) + vcore. Current (A)
        # is implied by vcore and ASIC power; omit to keep the row in the panel.
        pwr_ctx_bits: list[str] = []
        if asic_power is not None and asic_power_limit:
            pwr_ctx_bits.append(f"ASIC {asic_power:.0f}/{asic_power_limit:.0f} W")
        elif asic_power is not None:
            pwr_ctx_bits.append(f"ASIC {asic_power:.0f} W")
        if vcore is not None:
            pwr_ctx_bits.append(f"{vcore:.0f} mV")
        pwr_ctx = " \u00b7 ".join(pwr_ctx_bits) if pwr_ctx_bits else "\u2014"
        _ = current  # reserved for COMPACT mode fallback
        pwr_row = _telemetry_row("PWR", pwr_val, "", pwr_ctx)
        out.append_text(_side_border_line(pwr_row, inner_w))
        out.append("\n")
        # UTIL
        util_row = _telemetry_row(
            "UTIL",
            f"{util_pct} %",
            "",
            f"{active}/{total} active" if total else "\u2014",
        )
        out.append_text(_side_border_line(util_row, inner_w))
        out.append("\n")
        # DRAM
        dram_banks_en = getattr(tlm, "gddr_banks_enabled", None) if tlm else None
        dram_banks_tot = getattr(tlm, "gddr_banks_total", None) if tlm else None
        dram_temp = getattr(tlm, "gddr_max_temp", None) if tlm else None
        dram_errs = getattr(tlm, "gddr_uncorr_errs", None) if tlm else None
        if dram_banks_en is not None and dram_banks_tot is not None:
            dram_val = f"{dram_banks_en}/{dram_banks_tot} banks"
        else:
            dram_val = "\u2014"
        dram_ctx_bits: list[str] = []
        if dram_temp is not None:
            dram_ctx_bits.append(f"{dram_temp:.0f}\u00b0C")
        if dram_errs is not None:
            dram_ctx_bits.append(f"{dram_errs} errs")
        dram_ctx = " \u00b7 ".join(dram_ctx_bits) if dram_ctx_bits else "\u2014"
        dram_row = _telemetry_row(
            "DRAM",
            dram_val,
            "",
            dram_ctx,
            value_style=temp_hex(dram_temp) if dram_temp is not None else None,
        )
        out.append_text(_side_border_line(dram_row, inner_w))
        out.append("\n")
        # IO (PCIe). pyluwen's enabled_pcie isn't a lane bitmask -- it's an
        # opaque enum/code, so we don't speculate on lane counts; just show
        # link status from pcie_status (0 == up on Blackhole).
        pcie_ok = getattr(tlm, "pcie_status_ok", None) if tlm else None
        if pcie_ok is None:
            io_val, io_ctx, io_ctx_style = "PCIe", "\u2014", None
        elif pcie_ok:
            io_val, io_ctx, io_ctx_style = "PCIe", "link up", OK
        else:
            io_val, io_ctx, io_ctx_style = "PCIe", "link down", ERR
        io_row = _telemetry_row(
            "IO",
            io_val,
            "",
            io_ctx,
            ctx_style=io_ctx_style,
        )
        out.append_text(_side_border_line(io_row, inner_w))
        out.append("\n")
    elif size_mode == SizeMode.COMPACT:
        # One-line strip: "UTIL 62% · 46°C · 34W"
        bits = [f"{util_pct}%"]
        if temp is not None:
            bits.append(f"{temp:.0f}\u00b0C")
        if power is not None:
            bits.append(f"{power:.0f}W")
        line = Text()
        line.append("  UTIL ", style=FG_MUTED)
        line.append(" \u00b7 ".join(bits), style=FG)
        out.append_text(_side_border_line(line, inner_w))
        out.append("\n")
    # MICRO: no strip at all.

    # --- Column ruler ---
    if size_mode != SizeMode.MICRO:
        ruler = Text()
        ruler.append("   ")  # row-label column padding
        tensix_cols_r = _tensix_columns(chip)
        gap_g = "   " if cell_width == 2 else " "
        last_col = None
        for c in tensix_cols_r:
            if last_col is not None:
                if c == last_col + 1:
                    ruler.append(" ", style=FG_DIM)
                else:
                    ruler.append(gap_g, style=FG_DIM)
            if cell_width == 2:
                ruler.append(f"{c:02d}", style=FG_DIM)
            else:
                ruler.append(f"{c % 10}", style=FG_DIM)
            last_col = c
        out.append_text(_side_border_line(ruler, inner_w))
        out.append("\n")

    # --- Grid rows with row ruler (only rows containing Tensix cells) ---
    tensix_cols = _tensix_columns(chip)
    tensix_rows = _tensix_rows(chip)
    gap_glyph = "   " if cell_width == 2 else " "
    for idx, r in enumerate(tensix_rows):
        row_cells = chip.grid.cells[r]
        line = Text()
        show_label = (size_mode != SizeMode.MICRO) and not (
            size_mode == SizeMode.COMPACT and idx % 2 == 1
        )
        if show_label:
            line.append(f"{r:2d} ", style=FG_DIM)
        else:
            line.append("   ")
        last_col = None
        for c in tensix_cols:
            if last_col is not None:
                if c == last_col + 1:
                    line.append(" ")  # standard separator
                else:
                    line.append(gap_glyph)
            cell = row_cells[c]
            line.append_text(_render_cell_for_grid(cell, cell_width=cell_width, chip=chip))
            last_col = c
        out.append_text(_side_border_line(line, inner_w))
        out.append("\n")

    out.append_text(_bottom_border(inner_w))
    # Trailing newline so callers can append more lines.
    _ = rows
    return out


def render_chip_grid(chip: Chip, cell_width: int = 2) -> Text:
    """Back-compat: render a simple chip grid (header + rows) for tests.

    This is the old simple renderer -- still used by ``tests/test_grid.py``.
    The new panel renderer is :func:`render_chip_panel`.
    """
    if Text is None:
        raise RuntimeError("rich.Text unavailable -- install rich")

    out = Text()
    header = f"Chip {chip.chip_id} ({chip.board_type}, {chip.arch.value})"
    out.append(header + "\n", style="bold")
    for row_cells in chip.grid.cells:
        line = Text()
        for i, cell in enumerate(row_cells):
            if i > 0:
                line.append(" ")
            line.append_text(render_cell(cell, cell_width=cell_width))
        out.append_text(line)
        out.append("\n")
    return out


# ---------------------------------------------------------------------------
# Textual widgets (only available when textual is importable)
# ---------------------------------------------------------------------------


def _chip_widget_dims(chip: Chip, cell_width: int, size_mode: SizeMode) -> tuple[int, int]:
    """Cols and rows a CoreGridWidget needs."""
    cols, rows = GRID_SIZES[chip.arch.value]
    inner_w = _panel_width(chip, cell_width)
    width = inner_w + 2  # +2 for left/right border glyphs
    # Rows: top border (1) + strip + ruler + grid rows + bottom border (1)
    if size_mode == SizeMode.REGULAR:
        extras = 1 + 6 + 1 + 1  # top + 6-row strip + ruler + bottom
    elif size_mode == SizeMode.COMPACT:
        extras = 1 + 1 + 1 + 1  # top + 1-row strip + ruler + bottom
    else:
        extras = 1 + 1  # top + bottom
    return width, rows + extras


if _TEXTUAL_AVAILABLE:

    class CoreGridWidget(Widget):
        """Textual widget that renders a single chip's panel.

        Sparklines and ring-buffer history live on the ``TelemetrySource``;
        the widget reads them via ``source.history(chip_id, metric).render()``.
        """

        def __init__(
            self,
            chip: Chip,
            *,
            cell_width: int = 2,
            size_mode: SizeMode = SizeMode.REGULAR,
            letter: str | None = None,
            source=None,
            **kwargs,
        ) -> None:
            super().__init__(**kwargs)
            self._chip = chip
            self._cell_width = cell_width
            self._size_mode = size_mode
            self._letter = letter
            self._source = source
            self._last_fp: tuple | None = None
            w, h = _chip_widget_dims(chip, cell_width, size_mode)
            self.styles.width = w
            self.styles.height = h
            self.styles.margin = (0, 1) if size_mode == SizeMode.REGULAR else (0, 0)

        def update_cell_width(self, cell_width: int) -> None:
            if cell_width == self._cell_width:
                return  # no-op, don't flash
            self._cell_width = cell_width
            self._resync_dims()
            self._last_fp = None
            self.refresh()

        def update_size_mode(self, size_mode: SizeMode) -> None:
            if size_mode == self._size_mode:
                return  # no-op, don't flash
            self._size_mode = size_mode
            self._cell_width = 2 if size_mode == SizeMode.REGULAR else 1
            self._resync_dims()
            self._last_fp = None
            self.refresh()

        def _resync_dims(self) -> None:
            w, h = _chip_widget_dims(self._chip, self._cell_width, self._size_mode)
            self.styles.width = w
            self.styles.height = h

        def _display_fingerprint(self) -> tuple:
            """Coarse hash of visible state to decide whether to refresh.

            Quantizes telemetry so tick-to-tick micro-jitter (31.0W -> 33.0W,
            44C -> 45C) does NOT trigger a repaint -- only changes the user
            would notice on screen do. Without this, an idle chip's natural
            telemetry drift forces a refresh every tick and the whole panel
            flashes even though nothing visibly changed.
            """
            chip = self._chip
            tlm = getattr(chip, "_board_telemetry", None)
            cells: list[tuple] = []
            for row in chip.grid.cells:
                for c in row:
                    # Bucket to the 7-step gradient rather than the raw pct;
                    # cell glyph only changes when the bucket does.
                    bucket = -1
                    if c.metric is not None:
                        p = max(0.0, min(1.0, c.metric.overall_pct))
                        bucket = int(p * 7)  # 0..7, matches display buckets
                    cells.append((c.status.value, bucket))
            tlm_fp: tuple | None = None
            if tlm is not None:
                def _bucket(v, step):
                    return int(v // step) if v is not None else None
                tlm_fp = (
                    _bucket(tlm.aiclk, 50),              # 50 MHz steps
                    _bucket(tlm.asic_temperature, 2),    # 2 C steps
                    _bucket(tlm.power, 5),               # 5 W steps
                    _bucket(tlm.power_limit, 5),
                    _bucket(tlm.vcore, 10),              # 10 mV steps
                    _bucket(tlm.current, 5),             # 5 A steps
                    _bucket(tlm.gddr_max_temp, 2),
                    tlm.gddr_uncorr_errs,
                    tlm.gddr_banks_enabled,
                    tlm.pcie_status_ok,
                    tlm.arc_healths,
                )
            return (
                self._cell_width, self._size_mode.value, self._letter,
                tlm_fp, tuple(cells),
            )

        def update_chip(self, chip: Chip) -> None:
            self._chip = chip
            fp = self._display_fingerprint()
            if fp == self._last_fp:
                return  # nothing visible changed; skip the redraw
            self._last_fp = fp
            self.refresh()

        def set_source(self, source) -> None:
            self._source = source

        def _sparklines(self) -> dict[str, str]:
            out: dict[str, str] = {}
            if self._source is None:
                return out
            try:
                for metric in ("aiclk", "asic_temperature", "power", "util"):
                    sp = self._source.history(self._chip.chip_id, metric)
                    out[metric] = sp.render(width=7)
            except Exception:
                return {}
            return out

        def render(self) -> Text:  # type: ignore[override]
            return render_chip_panel(
                self._chip,
                cell_width=self._cell_width,
                size_mode=self._size_mode,
                letter=self._letter,
                sparklines=self._sparklines(),
            )

    class MultiChipGrid(Vertical):
        """Tiles multiple CoreGridWidgets side-by-side (or 2x4 stacked)."""

        def __init__(
            self,
            chipset: ChipSet,
            *,
            cell_width: int = 2,
            size_mode: SizeMode = SizeMode.REGULAR,
            source=None,
            stack_two_rows: bool = False,
            **kwargs,
        ) -> None:
            super().__init__(**kwargs)
            self._chipset = chipset
            self._cell_width = cell_width
            self._size_mode = size_mode
            self._source = source
            self._stack_two_rows = stack_two_rows
            self._children_widgets: list[CoreGridWidget] = []
            self._letters = _board_letters_for(chipset)

        def compose(self):  # type: ignore[override]
            letters = self._letters
            self._children_widgets = []
            if self._stack_two_rows and len(self._chipset.chips) == 8:
                from textual.widgets import Static
                row_a = Horizontal()
                row_b = Horizontal()
                widgets_a: list[CoreGridWidget] = []
                widgets_b: list[CoreGridWidget] = []
                for i, chip in enumerate(self._chipset.chips):
                    w = CoreGridWidget(
                        chip,
                        cell_width=self._cell_width,
                        size_mode=self._size_mode,
                        letter=letters.get(chip.chip_id),
                        source=self._source,
                    )
                    self._children_widgets.append(w)
                    (widgets_a if i < 4 else widgets_b).append(w)
                with row_a:
                    for w in widgets_a:
                        yield w
                with row_b:
                    for w in widgets_b:
                        yield w
                yield row_a
                yield Static("\u2504" * 40, classes="divider")
                yield row_b
                return
            row = Horizontal()
            with row:
                for chip in self._chipset.chips:
                    w = CoreGridWidget(
                        chip,
                        cell_width=self._cell_width,
                        size_mode=self._size_mode,
                        letter=letters.get(chip.chip_id),
                        source=self._source,
                    )
                    self._children_widgets.append(w)
                    yield w
            yield row

        def set_cell_width(self, cell_width: int) -> None:
            self._cell_width = cell_width
            for w in self._children_widgets:
                w.update_cell_width(cell_width)

        def set_size_mode(self, size_mode: SizeMode) -> None:
            self._size_mode = size_mode
            self._cell_width = 2 if size_mode == SizeMode.REGULAR else 1
            for w in self._children_widgets:
                w.update_size_mode(size_mode)

        def set_source(self, source) -> None:
            self._source = source
            for w in self._children_widgets:
                w.set_source(source)

        def refresh_chips(self, chipset: ChipSet | None = None) -> None:
            if chipset is not None:
                self._chipset = chipset
            for w, chip in zip(self._children_widgets, self._chipset.chips, strict=False):
                w.update_chip(chip)


# References kept for static analysers so unused imports don't trip ruff.
_ = (ACCENT, BUSY_SKIPPED_HEX, ERR, HARVESTED_HEX, OK, WARN, gradient_hex, FG_SOFT)

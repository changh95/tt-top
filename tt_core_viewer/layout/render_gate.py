"""Render-gate: compute whether the current terminal can fit the grid.

Pure functions (minus the Rich Text return of render_gate_box), no Textual
dependency -- safe to test in isolation.

Design §2.3, §4.2, §7.2.
"""

from __future__ import annotations

from tt_core_viewer.constants import GRID_SIZES, TENSIX_GRID_SIZES
from tt_core_viewer.model import ChipSet, GateResult, SizeMode, Topology

# ---------------------------------------------------------------------------
# Chrome budget (design §2.3)
# ---------------------------------------------------------------------------

# Per-chip panel border + 1-cell inside padding on each side: "│ … │" = 4 cols.
PER_CHIP_CHROME_COLS: int = 4
# Gap between tiled chips.
INTER_CHIP_GAP_COLS: int = 1
# Chrome rows consumed by:
#   * top bar (2 rows: border + content)
#   * panel top border (1 row)
#   * telemetry strip (4 rows in REGULAR)
#   * panel bottom border (1 row)
#   * bottom bar (3 rows: border + 2 content)
#   * small padding -- keep a row in hand for Textual's Header/Footer drift.
# Actual per-tier rows are handled inside _chrome_rows_for_mode; this constant
# is the REGULAR baseline used by `required_rows(chipset)` for back-compat.
CHROME_ROWS: int = 7


# Minimum column budget a chip panel can claim, indexed by SizeMode.
def _cell_width_for(mode: SizeMode) -> int:
    return 2 if mode == SizeMode.REGULAR else 1


def _chrome_rows_for_mode(mode: SizeMode) -> int:
    """Chrome rows above+below the grid for a given size mode.

    Returned value is what `required_rows` adds to the per-chip grid height:
      * top bar: 2 rows
      * bottom bar: 3 rows
      * panel borders: 2 rows (top + bottom)
      * telemetry strip: 4 (REGULAR) / 1 (COMPACT) / 0 (MICRO)
      * column-ruler row: 1 (REGULAR/COMPACT) / 0 (MICRO)
      * padding: 1 row of headroom for Textual drift
    """
    top_bottom_bars = 2 + 3
    panel_borders = 2
    padding = 1
    if mode == SizeMode.REGULAR:
        # CLK + TEMP + PWR + UTIL + DRAM + IO = 6 rows.
        strip = 6
        ruler = 1
    elif mode == SizeMode.COMPACT:
        strip = 1
        ruler = 1
    else:  # MICRO
        strip = 0
        ruler = 0
    return top_bottom_bars + panel_borders + strip + ruler + padding


def _tensix_cols_for_arch(arch_value: str) -> int:
    """Return the count of Tensix columns actually rendered for this arch.

    Blackhole: cols 1-7 and 10-16 (14 tensix, 3 non-tensix).
    Wormhole: cols 1-4 and 6-9 (8 tensix, 2 non-tensix).
    """
    if arch_value == "BLACKHOLE":
        return 14
    if arch_value == "WORMHOLE":
        return 8
    # Fallback: assume all columns are Tensix.
    chip_cols, _ = GRID_SIZES[arch_value]
    return chip_cols


def _arch_has_noc_band(arch_value: str) -> bool:
    """Architectures with a mid-grid NON_TENSIX band (gets a single 3-char gap)."""
    return arch_value in ("BLACKHOLE", "WORMHOLE")


def _per_chip_width(arch_value: str, cell_width: int) -> int:
    """Cols one chip panel occupies at a given cell width.

    Rendered columns are only Tensix columns, separated by a single space,
    with one collapsed gap where the mid-grid NOC band is (3 chars at
    cell_width=2, 1 char at cell_width=1).
    """
    n_tensix = _tensix_cols_for_arch(arch_value)
    grid_w = n_tensix * cell_width + (n_tensix - 1)
    if _arch_has_noc_band(arch_value):
        grid_w += 3 if cell_width == 2 else 1
    # Panel chrome: `│ ` left (2) + grid + row label (3) + ` │` right (2) = grid_w + 7
    # Matches `_panel_width()` in grid.py (grid_w + 4 inner) + 2 side borders.
    return grid_w + PER_CHIP_CHROME_COLS + 2  # borders + row-label prefix (3ch net)


def _single_row_width(chipset: ChipSet, cell_width: int) -> int:
    per = _per_chip_width(chipset.arch.value, cell_width)
    n = len(chipset.chips)
    return per * n + max(0, (n - 1) * INTER_CHIP_GAP_COLS)


def _stacked_row_width(chipset: ChipSet, cell_width: int) -> int:
    """Width when OCTO_P150A stacks to 2 rows of 4."""
    per = _per_chip_width(chipset.arch.value, cell_width)
    return per * 4 + 3 * INTER_CHIP_GAP_COLS


def required_cols(chipset: ChipSet, cell_width: int) -> int:
    """Cols required for a single-row tiling at `cell_width` (back-compat)."""
    return _single_row_width(chipset, cell_width)


def required_rows(chipset: ChipSet) -> int:
    """Rows required for a single chip panel (REGULAR mode, back-compat)."""
    _cols, rows = TENSIX_GRID_SIZES.get(chipset.arch.value, GRID_SIZES[chipset.arch.value])
    return rows + _chrome_rows_for_mode(SizeMode.REGULAR)


def _rows_for_layout(chipset: ChipSet, mode: SizeMode, stack_two_rows: bool) -> int:
    _cols, rows = TENSIX_GRID_SIZES.get(chipset.arch.value, GRID_SIZES[chipset.arch.value])
    chrome = _chrome_rows_for_mode(mode)
    if stack_two_rows:
        per_panel_rows = rows
        if mode == SizeMode.REGULAR:
            per_panel_rows += 1 + 6 + 2  # ruler + 6-row strip + borders
        elif mode == SizeMode.COMPACT:
            per_panel_rows += 1 + 1 + 2
        else:  # MICRO
            per_panel_rows += 0 + 0 + 2
        divider = 1
        return 2 + 3 + 1 + per_panel_rows * 2 + divider  # topbar+bottombar+padding
    return rows + chrome


def _cols_for_layout(chipset: ChipSet, mode: SizeMode, stack_two_rows: bool) -> int:
    cell_width = _cell_width_for(mode)
    if stack_two_rows:
        return _stacked_row_width(chipset, cell_width)
    return _single_row_width(chipset, cell_width)


def _try_mode(
    chipset: ChipSet,
    terminal_cols: int,
    terminal_rows: int,
    mode: SizeMode,
) -> tuple[bool, int, int, bool]:
    """Return (fits, req_cols, req_rows, stack_two_rows) for a given mode.

    For OCTO_P150A, if a single row doesn't fit width-wise, try stacking into
    two rows of 4.
    """
    # Single-row layout first.
    req_cols = _cols_for_layout(chipset, mode, stack_two_rows=False)
    req_rows = _rows_for_layout(chipset, mode, stack_two_rows=False)
    if terminal_cols >= req_cols and terminal_rows >= req_rows:
        return True, req_cols, req_rows, False

    # For 8xp150a, fall back to 2-row stacking.
    if chipset.topology == Topology.OCTO_P150A:
        s_cols = _cols_for_layout(chipset, mode, stack_two_rows=True)
        s_rows = _rows_for_layout(chipset, mode, stack_two_rows=True)
        if terminal_cols >= s_cols and terminal_rows >= s_rows:
            return True, s_cols, s_rows, True
        # Report whichever layout came closer (single if cols fits, else stacked).
        if terminal_cols >= s_cols:  # stacked cols fit but not rows
            return False, s_cols, s_rows, True
        return False, req_cols, req_rows, False

    return False, req_cols, req_rows, False


def check(
    chipset: ChipSet,
    terminal_cols: int,
    terminal_rows: int,
    *,
    forced_mode: SizeMode | None = None,
) -> GateResult:
    """Run the render gate.

    Tries modes largest-first (REGULAR -> COMPACT -> MICRO) and returns the
    largest one that fits. If the caller supplies ``forced_mode``, the gate
    respects it when it fits at terminal dims; when the user forces a LARGER
    mode than fits, the gate falls back to the largest fitting mode and logs
    a WARNING. When the user forces a smaller mode than necessary, that
    smaller mode is honored.

    Returns a :class:`GateResult` with ``passed=True`` and a populated
    ``size_mode`` on success, or ``passed=False`` with shortfall info on
    failure. The ``message`` is a short single-line summary; widgets should
    call :func:`render_gate_box` to render the full actionable box.
    """
    from tt_core_viewer.logging_setup import get_logger
    logger = get_logger()

    candidate_order = (SizeMode.REGULAR, SizeMode.COMPACT, SizeMode.MICRO)

    # If the user forces a smaller mode, respect it (but still verify it fits).
    if forced_mode is not None:
        fits, req_c, req_r, stacked = _try_mode(chipset, terminal_cols, terminal_rows, forced_mode)
        if fits:
            return GateResult(
                passed=True,
                message=None,
                cell_width=_cell_width_for(forced_mode),
                size_mode=forced_mode,
                required_cols=req_c,
                required_rows=req_r,
                terminal_cols=terminal_cols,
                terminal_rows=terminal_rows,
                stack_two_rows=stacked,
            )
        # User's forced mode doesn't fit; try strictly smaller modes.
        forced_idx = candidate_order.index(forced_mode)
        smaller = candidate_order[forced_idx + 1:]
        for mode in smaller:
            fits, req_c, req_r, stacked = _try_mode(chipset, terminal_cols, terminal_rows, mode)
            if fits:
                logger.warning(
                    "forced size_mode=%s doesn't fit %dx%d; falling back to %s",
                    forced_mode.value,
                    terminal_cols,
                    terminal_rows,
                    mode.value,
                )
                return GateResult(
                    passed=True,
                    message=None,
                    cell_width=_cell_width_for(mode),
                    size_mode=mode,
                    required_cols=req_c,
                    required_rows=req_r,
                    terminal_cols=terminal_cols,
                    terminal_rows=terminal_rows,
                    stack_two_rows=stacked,
                )
        # Fall through to normal failure path using the smallest mode's dims.
        fallback = SizeMode.MICRO
        _, req_c, req_r, stacked = _try_mode(chipset, terminal_cols, terminal_rows, fallback)
        return _fail_result(chipset, terminal_cols, terminal_rows, fallback, req_c, req_r, stacked)

    # Default: largest-fits-first.
    for mode in candidate_order:
        fits, req_c, req_r, stacked = _try_mode(chipset, terminal_cols, terminal_rows, mode)
        if fits:
            return GateResult(
                passed=True,
                message=None,
                cell_width=_cell_width_for(mode),
                size_mode=mode,
                required_cols=req_c,
                required_rows=req_r,
                terminal_cols=terminal_cols,
                terminal_rows=terminal_rows,
                stack_two_rows=stacked,
            )

    # Nothing fits -- return MICRO's requirements as the minimum.
    fallback = SizeMode.MICRO
    _, req_c, req_r, stacked = _try_mode(chipset, terminal_cols, terminal_rows, fallback)
    return _fail_result(chipset, terminal_cols, terminal_rows, fallback, req_c, req_r, stacked)


def _fail_result(
    chipset: ChipSet,
    cols: int,
    rows: int,
    mode: SizeMode,
    req_cols: int,
    req_rows: int,
    stacked: bool,
) -> GateResult:
    short_c = max(0, req_cols - cols)
    short_r = max(0, req_rows - rows)
    chip_count = len(chipset.chips)
    msg = (
        f"terminal too small: {chipset.topology.value} ({chip_count} x {chipset.arch.value}) "
        f"requires {req_cols}x{req_rows}, have {cols}x{rows} "
        f"(short by {short_c} cols, {short_r} rows). "
        f"Resize, zoom out (Ctrl+-), or run in tmux/fullscreen."
    )
    return GateResult(
        passed=False,
        message=msg,
        cell_width=_cell_width_for(mode),
        size_mode=mode,
        required_cols=req_cols,
        required_rows=req_rows,
        terminal_cols=cols,
        terminal_rows=rows,
        short_cols=short_c,
        short_rows=short_r,
        stack_two_rows=stacked,
    )


def _box_line(left: str, inner: str, right: str, width: int) -> str:
    """Render a rounded-box inner line. `inner` is padded/truncated to width-2."""
    body = inner
    if len(body) < width - 2:
        body = body + " " * (width - 2 - len(body))
    elif len(body) > width - 2:
        body = body[: width - 2]
    return left + body + right


def render_gate_box(
    result: GateResult,
    terminal_cols: int,
    terminal_rows: int,
    chipset: ChipSet,
):
    """Render the actionable too-small box as a Rich Text.

    The returned object is a ``rich.text.Text`` laid out line-by-line. The
    caller is responsible for centering it inside its Static widget.
    """
    try:
        from rich.text import Text
    except ImportError:  # pragma: no cover - rich is a declared dep
        Text = None  # type: ignore

    from tt_core_viewer.layout.color import ERR, FG, FG_MUTED, FG_SOFT, OK

    topology = chipset.topology.value
    chip_count = len(chipset.chips)
    arch = chipset.arch.value.title() if chipset.arch.value != "BLACKHOLE" else "Blackhole"
    req_c = result.required_cols
    req_r = result.required_rows
    short_c = result.short_cols
    short_r = result.short_rows

    # Box inner width: widest content line + padding.
    lines: list[tuple[str, str | None]] = []  # (text, style)
    lines.append(("", None))
    lines.append((f"  topology   {topology} \u00b7 {chip_count} \u00d7 {arch}", FG_SOFT))
    lines.append((f"  required   {req_c} \u00d7 {req_r}", FG_SOFT))
    # Current: color each dim red/green depending on shortfall.
    dim_c_style = ERR if short_c > 0 else OK
    dim_r_style = ERR if short_r > 0 else OK
    lines.append(("__CURRENT__", None))  # rendered specially below
    short_text = f"short by {short_c} col{'s' if short_c != 1 else ''} \u00b7 {short_r} row{'s' if short_r != 1 else ''}"
    lines.append((f"  shortfall  {short_text}", FG_SOFT))
    lines.append(("", None))
    lines.append(("  resize the terminal to continue:", FG))
    lines.append(("    \u2022 drag the window wider/taller", FG_MUTED))
    lines.append(("    \u2022 zoom out (Ctrl+-)", FG_MUTED))
    lines.append(("    \u2022 or run in tmux / a full-screen terminal", FG_MUTED))

    # Measure width.
    current_line = f"  current    {terminal_cols}\u00d7{terminal_rows}"
    raw_widths = [len(t) for t, _ in lines if t != "__CURRENT__"]
    raw_widths.append(len(current_line) + 20)  # pad for shortfall hint
    title = " terminal too small "
    raw_widths.append(len(title) + 8)
    width = max(raw_widths) + 4
    # Keep it narrow enough to fit small terminals.
    width = min(width, max(40, terminal_cols - 2))

    if Text is None:
        # Minimal plain-string rendering for tests without rich.
        out_lines = [
            "\u256d\u2500" + title + "\u2500" * max(1, width - 2 - len(title) - 1) + "\u256e"
        ]
        for text, _style in lines:
            if text == "__CURRENT__":
                body = f"  current    {terminal_cols}\u00d7{terminal_rows}"
                out_lines.append(_box_line("\u2502", body, "\u2502", width))
            else:
                out_lines.append(_box_line("\u2502", text, "\u2502", width))
        out_lines.append("\u2570" + "\u2500" * (width - 2) + "\u256f")
        return "\n".join(out_lines)

    out = Text()
    # Top border with title.
    top_fill = "\u2500" * max(1, width - 2 - len(title) - 1)
    out.append("\u256d\u2500", style=FG_MUTED)
    out.append(title, style=FG)
    out.append(top_fill + "\u256e\n", style=FG_MUTED)

    for text, style in lines:
        out.append("\u2502", style=FG_MUTED)
        if text == "__CURRENT__":
            body = "  current    "
            pad_to = width - 2
            c_text = f"{terminal_cols}"
            r_text = f"{terminal_rows}"
            rest = f"  ({'ok' if short_c == 0 else 'short ' + str(short_c) + ' cols'}/"
            rest += f"{'ok' if short_r == 0 else 'short ' + str(short_r) + ' rows'})"
            line = Text()
            line.append(body, style=FG_SOFT)
            line.append(c_text, style=dim_c_style)
            line.append("\u00d7", style=FG_SOFT)
            line.append(r_text, style=dim_r_style)
            line.append(rest, style=FG_MUTED)
            # Pad to inner width.
            plain_len = len(body) + len(c_text) + 1 + len(r_text) + len(rest)
            if plain_len < pad_to:
                line.append(" " * (pad_to - plain_len))
            else:
                # Truncate -- shouldn't happen at width>=40.
                pass
            out.append_text(line)
        else:
            body = text
            if len(body) < width - 2:
                body = body + " " * (width - 2 - len(body))
            elif len(body) > width - 2:
                body = body[: width - 2]
            out.append(body, style=style or FG)
        out.append("\u2502\n", style=FG_MUTED)

    out.append("\u2570" + "\u2500" * (width - 2) + "\u256f", style=FG_MUTED)
    return out

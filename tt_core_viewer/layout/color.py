"""Color mapping for cell utilization, cell status, and chrome tokens.

V2 palette: 7-step gradient per design §5 + semantic chrome tokens used by
Textual widgets.

Notes:
  * `utilization_color(pct)` returns a Rich ``Style`` whose ``color`` is the
    hex string of the bucket. Callers that only need the hex can read
    ``gradient_hex(pct)``.
  * ``NON_TENSIX`` has no color; callers MUST render it as a gap, not a cell.
"""

from __future__ import annotations

from tt_core_viewer.model import CellStatus

try:
    from rich.style import Style
except ImportError:  # pragma: no cover - rich is a declared dep
    class Style:  # minimal fallback for unit tests without rich
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            # Expose canonical attribute names so tests that introspect
            # `getattr(style, 'color', None)` still work with the fallback.
            for k, v in kwargs.items():
                setattr(self, k, v)

        def __repr__(self):
            parts = []
            for k, v in sorted(self.kwargs.items()):
                parts.append(f"{k}={v!r}")
            return "Style(" + ", ".join(parts) + ")"

        def __str__(self):
            # Render so tests that search "green"/"red"/"yellow" in str(style) work.
            bits = []
            color = self.kwargs.get("color")
            if color:
                bits.append(str(color))
            if self.kwargs.get("dim"):
                bits.append("dim")
            if self.kwargs.get("strike"):
                bits.append("strike")
            if self.kwargs.get("bold"):
                bits.append("bold")
            return " ".join(bits)

        def __eq__(self, other):
            return isinstance(other, Style) and self.kwargs == other.kwargs

        def __hash__(self):
            return hash(tuple(sorted(self.kwargs.items())))


# ---------------------------------------------------------------------------
# 7-step utilization gradient (design §5)
# ---------------------------------------------------------------------------

# Bucket upper bounds as percentages 0-100 (exclusive upper edge treatment:
# value == boundary belongs to the lower bucket, i.e. 10 -> bucket 1).
# The last boundary is 100 (inclusive upper).
GRADIENT: tuple[str, ...] = (
    "#1f6b3a",  # 0:  0-10   dark green    (cold / idle)
    "#2a8a4a",  # 1: 10-25   green         (low)
    "#3fb950",  # 2: 25-40   bright green  (moderate-low)
    "#9bc74a",  # 3: 40-55   lime          (moderate)
    "#d29922",  # 4: 55-70   amber         (warm)
    "#f0883e",  # 5: 70-85   orange        (hot)
    "#f85149",  # 6: 85-100  red           (saturated)
)

# Bucket breakpoints expressed as 0..100 percentages.
# value <  10  -> bucket 0
# value <  25  -> bucket 1
# ...
# value <= 100 -> bucket 6
_BUCKET_EDGES: tuple[int, ...] = (10, 25, 40, 55, 70, 85)


# ---------------------------------------------------------------------------
# Special status tokens (design §3.3)
# ---------------------------------------------------------------------------

BUSY_SKIPPED_HEX: str = "#c558c5"  # magenta
HARVESTED_HEX: str = "#3b3f46"     # grey, render with strikethrough
NON_TENSIX_HEX: None = None        # callers render as a gap -- NOT a cell

# Non-Tensix infrastructure cell colors. Distinct hues by function.
ARC_HEX: str = "#ffa657"           # orange (management MCU)
PCIE_HEX: str = "#58a6ff"          # blue  (host IO)
DRAM_HEX: str = "#bc8cff"          # violet (memory)
ETH_HEX: str = "#39d0d8"           # cyan  (networking)
ROUTER_HEX: str = "#4d5661"        # FG_DIM equivalent


# ---------------------------------------------------------------------------
# Chrome tokens (design §5, Textual CSS consumers)
# ---------------------------------------------------------------------------

BG: str = "#0a0d12"
PANEL: str = "#11161d"
CHROME: str = "#2a323d"
CHROME_HI: str = "#3b4656"
FG: str = "#e6edf3"
FG_SOFT: str = "#b8c2cd"
FG_MUTED: str = "#7d8590"
FG_DIM: str = "#4d5661"
ACCENT: str = "#58a6ff"
ACCENT_HI: str = "#79b8ff"
OK: str = "#3fb950"
WARN: str = "#d29922"
ERR: str = "#f85149"


__all__ = [
    "GRADIENT",
    "BUSY_SKIPPED_HEX",
    "HARVESTED_HEX",
    "NON_TENSIX_HEX",
    "ARC_HEX",
    "PCIE_HEX",
    "DRAM_HEX",
    "ETH_HEX",
    "ROUTER_HEX",
    "BG",
    "PANEL",
    "CHROME",
    "CHROME_HI",
    "FG",
    "FG_SOFT",
    "FG_MUTED",
    "FG_DIM",
    "ACCENT",
    "ACCENT_HI",
    "OK",
    "WARN",
    "ERR",
    "gradient_bucket",
    "gradient_hex",
    "temp_hex",
    "utilization_color",
    "status_color",
]


def gradient_bucket(pct: float) -> int:
    """Map a 0.0-1.0 utilization to a bucket index 0-6 per design §5.

    Ranges per §5 read as left-open / right-closed on the lower end:
      bucket 0: 0-10   (0.0 <= x < 0.10)
      bucket 1: 10-25  (0.10 <= x < 0.25)
      ...
      bucket 6: 85-100 (0.85 <= x <= 1.00)

    So the edge value belongs to the *upper* bucket: 10% -> 1, 25% -> 2.
    """
    if pct < 0.0:
        pct = 0.0
    elif pct > 1.0:
        pct = 1.0
    # Multiply with a small epsilon-free integer-compatible form.
    # Round-trip via round() avoids float jitter on values like 0.10 * 100.
    p = round(pct * 1000.0) / 10.0
    for i, edge in enumerate(_BUCKET_EDGES):
        if p < edge:
            return i
    return len(_BUCKET_EDGES)  # == 6


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


def gradient_hex(pct: float) -> str:
    """Hex color string for a 0.0-1.0 utilization.

    Linearly interpolates between the 7 gradient anchors in RGB space,
    giving a smooth color ramp (effectively ~256 visible levels) rather
    than 7 discrete buckets.
    """
    if pct <= 0.0:
        return GRADIENT[0]
    if pct >= 1.0:
        return GRADIENT[-1]
    n = len(GRADIENT) - 1              # 6 segments between 7 anchors
    pos = pct * n                      # 0.0 .. n
    idx = int(pos)                     # segment index 0..n-1
    t = pos - idx                      # 0..1 within segment
    r1, g1, b1 = _hex_to_rgb(GRADIENT[idx])
    r2, g2, b2 = _hex_to_rgb(GRADIENT[idx + 1])
    return _rgb_to_hex(
        round(r1 + (r2 - r1) * t),
        round(g1 + (g2 - g1) * t),
        round(b1 + (b2 - b1) * t),
    )


def temp_hex(temp_c: float | None) -> str:
    """Pick a heat-gradient color for a temperature in degrees Celsius.

    Tuned for Tenstorrent NPUs (idle ~35-45 C, typical 50-65, throttle ~85):
        < 45  : GRADIENT[0] dark green (very cool)
        45-55 : GRADIENT[2] green
        55-65 : GRADIENT[3] lime
        65-75 : GRADIENT[4] amber
        75-85 : GRADIENT[5] orange
        >= 85 : GRADIENT[6] red
    None -> FG_MUTED.
    """
    if temp_c is None:
        return FG_MUTED
    if temp_c < 45:
        return GRADIENT[0]
    if temp_c < 55:
        return GRADIENT[2]
    if temp_c < 65:
        return GRADIENT[3]
    if temp_c < 75:
        return GRADIENT[4]
    if temp_c < 85:
        return GRADIENT[5]
    return GRADIENT[6]


def utilization_color(pct: float) -> Style:
    """Map a 0.0..1.0 utilization to a Rich Style (7-step gradient)."""
    return Style(color=gradient_hex(pct))


def status_color(status: CellStatus) -> Style | None:
    """Return a Rich Style for a non-utilization cell status.

    Returns None for ``NON_TENSIX`` -- callers MUST render that as a gap
    (two spaces in 2-char mode), not a grey cell.
    """
    if status == CellStatus.HARVESTED:
        return Style(color=HARVESTED_HEX, dim=True, strike=True)
    if status == CellStatus.BUSY_SKIPPED:
        return Style(color=BUSY_SKIPPED_HEX)
    if status == CellStatus.NON_TENSIX:
        return None
    if status == CellStatus.ARC:
        return Style(color=ARC_HEX, bold=True)
    if status == CellStatus.PCIE:
        return Style(color=PCIE_HEX, bold=True)
    if status == CellStatus.DRAM:
        return Style(color=DRAM_HEX, bold=True)
    if status == CellStatus.ETH:
        return Style(color=ETH_HEX, bold=True)
    if status == CellStatus.ROUTER:
        return Style(color=ROUTER_HEX)
    # ACTIVE without metric: default foreground.
    return Style(color=FG)

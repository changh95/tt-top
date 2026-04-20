"""Color token + 7-step gradient tests (design §5)."""

from __future__ import annotations

from tt_core_viewer.layout import color as C
from tt_core_viewer.layout.color import (
    BUSY_SKIPPED_HEX,
    GRADIENT,
    HARVESTED_HEX,
    gradient_bucket,
    gradient_hex,
    status_color,
    utilization_color,
)
from tt_core_viewer.model import CellStatus


def test_gradient_has_seven_buckets():
    assert len(GRADIENT) == 7


def test_gradient_hex_values_exact():
    # Design §5 pins these exact hex values.
    assert GRADIENT == (
        "#1f6b3a",
        "#2a8a4a",
        "#3fb950",
        "#9bc74a",
        "#d29922",
        "#f0883e",
        "#f85149",
    )


def test_gradient_bucket_low():
    assert gradient_bucket(0.00) == 0
    assert gradient_bucket(0.05) == 0
    assert gradient_bucket(0.099) == 0


def test_gradient_bucket_boundaries():
    # Design §5 ranges: bucket N starts at the lower edge.
    # bucket 0: 0-10, bucket 1: 10-25, bucket 2: 25-40, etc.
    # Edge values belong to the upper bucket (10% -> bucket 1).
    assert gradient_bucket(0.099) == 0
    assert gradient_bucket(0.10) == 1
    assert gradient_bucket(0.249) == 1
    assert gradient_bucket(0.25) == 2
    assert gradient_bucket(0.40) == 3
    assert gradient_bucket(0.55) == 4
    assert gradient_bucket(0.70) == 5
    assert gradient_bucket(0.85) == 6


def test_gradient_bucket_mid_ranges():
    assert gradient_bucket(0.11) == 1
    assert gradient_bucket(0.26) == 2
    assert gradient_bucket(0.41) == 3
    assert gradient_bucket(0.56) == 4
    assert gradient_bucket(0.71) == 5
    assert gradient_bucket(0.86) == 6


def test_gradient_bucket_high():
    assert gradient_bucket(0.95) == 6
    assert gradient_bucket(1.00) == 6


def test_gradient_bucket_clamps():
    assert gradient_bucket(-0.5) == 0
    assert gradient_bucket(1.5) == 6


def test_gradient_hex_anchors_preserved():
    """The 7 gradient anchors are reachable exactly at their mathematical
    positions (0, 1/6, 2/6, ..., 1.0) so the endpoints are stable."""
    n = len(GRADIENT) - 1
    for i, expected in enumerate(GRADIENT):
        assert gradient_hex(i / n) == expected


def test_gradient_hex_interpolates_between_anchors():
    """Values between anchor positions produce smooth interpolated colors,
    not snapped-to-bucket anchor values."""
    # 0.08 sits between anchors 0 and 1 (1/6 ~= 0.167), so the result should
    # differ from both endpoints.
    c = gradient_hex(0.08)
    assert c != GRADIENT[0]
    assert c != GRADIENT[1]
    # But it stays in the ballpark -- first 2 hex chars (R channel) between the
    # two anchors.
    r_low = int(GRADIENT[0][1:3], 16)
    r_high = int(GRADIENT[1][1:3], 16)
    r_interp = int(c[1:3], 16)
    assert min(r_low, r_high) <= r_interp <= max(r_low, r_high)


def test_utilization_color_returns_hex_style():
    """utilization_color produces a Style whose color is a hex value."""
    s = utilization_color(0.50)
    c = getattr(s, "color", None)
    assert c is not None
    # Rich wraps the hex in a Color() repr; just confirm a `#rrggbb` is in there.
    assert "#" in str(c)


def test_status_busy_skipped_hex():
    s = status_color(CellStatus.BUSY_SKIPPED)
    assert s is not None
    assert BUSY_SKIPPED_HEX in str(getattr(s, "color", None) or "")


def test_status_harvested_hex_and_strike():
    s = status_color(CellStatus.HARVESTED)
    assert s is not None
    assert HARVESTED_HEX in str(getattr(s, "color", None) or "")
    # Rich's Style surface `strike` attribute when `strike=True` was passed.
    rep = str(s).lower()
    assert "strike" in rep or getattr(s, "strike", False)


def test_status_non_tensix_returns_none():
    """NON_TENSIX must be rendered as a gap, not a grey cell -- so it yields no style."""
    assert status_color(CellStatus.NON_TENSIX) is None


def test_chrome_tokens_are_hex_strings():
    # Sanity check: every chrome token is a # hex code (or None for NON_TENSIX).
    for name in (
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
    ):
        val = getattr(C, name)
        assert isinstance(val, str) and val.startswith("#"), f"{name}={val!r}"
    assert C.NON_TENSIX_HEX is None

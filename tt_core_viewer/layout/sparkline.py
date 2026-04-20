"""Tiny ring-buffer sparkline for per-chip telemetry rows.

Design §3.2, §7.3. The sparkline stays on the telemetry source (see
``TelemetrySource.push_sample``) so SizeMode / mode swaps don't wipe history.

Usage::

    sp = Sparkline(capacity=12)
    sp.push(0.1); sp.push(0.5); sp.push(0.9)
    print(sp.render(width=7))  # "▁▅█    "
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable

# 8 eighths-block glyphs for the sparkline. Index 0 == lowest, 7 == highest.
BLOCKS: str = "\u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588"
# Used when the buffer is empty or all values are equal: render a flat floor.
_EMPTY_GLYPH: str = " "
_FLAT_GLYPH: str = BLOCKS[0]  # "▁"


class Sparkline:
    """Fixed-capacity ring buffer that renders as a sparkline string.

    Empty buffer renders as ``width`` spaces. A buffer with one sample or an
    all-equal buffer renders as a flat ``▁`` line, never blanks -- a single
    sample is still signal.
    """

    __slots__ = ("_capacity", "_buf")

    def __init__(self, capacity: int = 12) -> None:
        if capacity <= 0:
            raise ValueError(f"capacity must be > 0 (got {capacity})")
        self._capacity = capacity
        self._buf: deque[float] = deque(maxlen=capacity)

    @property
    def capacity(self) -> int:
        return self._capacity

    def __len__(self) -> int:
        return len(self._buf)

    def __iter__(self):
        return iter(self._buf)

    def push(self, value: float | int | None) -> None:
        """Append one sample. ``None`` / non-finite values are coerced to 0.0."""
        if value is None:
            self._buf.append(0.0)
            return
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 0.0
        if v != v:  # NaN
            v = 0.0
        self._buf.append(v)

    def extend(self, values: Iterable[float]) -> None:
        for v in values:
            self.push(v)

    def clear(self) -> None:
        self._buf.clear()

    def latest(self) -> float | None:
        if not self._buf:
            return None
        return self._buf[-1]

    def render(self, width: int = 7) -> str:
        """Render the last ``width`` samples as a unicode sparkline.

        Fewer samples than ``width`` -> right-aligned, leading spaces. Empty
        buffer -> all spaces. All-equal samples -> flat floor ``▁``.
        """
        if width <= 0:
            return ""
        if not self._buf:
            return _EMPTY_GLYPH * width

        # Take the tail `width` samples.
        samples = list(self._buf)[-width:]
        lo = min(samples)
        hi = max(samples)

        if hi == lo:
            line = _FLAT_GLYPH * len(samples)
        else:
            span = hi - lo
            line_chars = []
            n_blocks = len(BLOCKS)
            for v in samples:
                # Normalize [lo, hi] -> [0, n_blocks-1].
                idx = int((v - lo) / span * (n_blocks - 1) + 0.5)
                if idx < 0:
                    idx = 0
                elif idx >= n_blocks:
                    idx = n_blocks - 1
                line_chars.append(BLOCKS[idx])
            line = "".join(line_chars)

        if len(line) < width:
            line = _EMPTY_GLYPH * (width - len(line)) + line
        return line


__all__ = ["BLOCKS", "Sparkline"]

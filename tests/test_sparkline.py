"""Sparkline ring-buffer tests."""

from __future__ import annotations

import pytest

from tt_core_viewer.layout.sparkline import BLOCKS, Sparkline


def test_empty_renders_spaces():
    sp = Sparkline(capacity=12)
    assert sp.render(width=7) == " " * 7


def test_single_sample_renders_flat_line():
    sp = Sparkline(capacity=12)
    sp.push(0.5)
    out = sp.render(width=7)
    # One character of content, right-aligned.
    assert out.endswith(BLOCKS[0])
    assert out.startswith(" " * 6)


def test_all_equal_renders_flat_line():
    sp = Sparkline(capacity=12)
    for _ in range(7):
        sp.push(10.0)
    assert sp.render(width=7) == BLOCKS[0] * 7


def test_rollover_respects_capacity():
    sp = Sparkline(capacity=3)
    sp.push(1.0)
    sp.push(2.0)
    sp.push(3.0)
    sp.push(4.0)  # should drop the 1.0
    assert list(sp) == [2.0, 3.0, 4.0]
    assert len(sp) == 3


def test_render_uses_last_width_samples():
    sp = Sparkline(capacity=20)
    for v in range(10):
        sp.push(float(v))
    rendered = sp.render(width=5)
    assert len(rendered) == 5


def test_render_monotonic_increasing_samples():
    sp = Sparkline(capacity=8)
    for v in range(8):
        sp.push(float(v))
    out = sp.render(width=8)
    # First char is lowest bucket, last is highest.
    assert out[0] == BLOCKS[0]
    assert out[-1] == BLOCKS[-1]


def test_push_handles_none_and_bad_values():
    sp = Sparkline(capacity=4)
    sp.push(None)
    sp.push("nope")
    sp.push(float("nan"))
    sp.push(42.0)
    assert len(sp) == 4


def test_capacity_validation():
    with pytest.raises(ValueError):
        Sparkline(capacity=0)
    with pytest.raises(ValueError):
        Sparkline(capacity=-1)


def test_clear():
    sp = Sparkline(capacity=3)
    sp.push(1.0)
    sp.push(2.0)
    sp.clear()
    assert len(sp) == 0
    assert sp.render(width=3) == "   "


def test_latest():
    sp = Sparkline(capacity=3)
    assert sp.latest() is None
    sp.push(1.0)
    assert sp.latest() == 1.0
    sp.push(2.0)
    assert sp.latest() == 2.0


def test_extend():
    sp = Sparkline(capacity=5)
    sp.extend([1.0, 2.0, 3.0])
    assert list(sp) == [1.0, 2.0, 3.0]


def test_render_width_zero_returns_empty():
    sp = Sparkline(capacity=4)
    sp.push(1.0)
    assert sp.render(width=0) == ""

"""Ring-buffer tests on the TelemetrySource (design §7.3)."""

from __future__ import annotations

from tt_core_viewer.layout.sparkline import Sparkline
from tt_core_viewer.telemetry.base import TelemetrySource


class _Dummy(TelemetrySource):
    def sample(self, chipset):
        return {}

    def estimate_scan_time_us(self, chipset):
        return 0.0


def test_history_is_created_on_demand():
    src = _Dummy()
    sp = src.history(chip_id=0, metric="util")
    assert isinstance(sp, Sparkline)
    assert len(sp) == 0


def test_history_pushes_and_caps_at_capacity():
    src = _Dummy()
    for v in range(25):
        src.push_sample(chip_id=0, metric="util", value=float(v))
    sp = src.history(0, "util")
    # Default capacity is 12.
    assert len(sp) == 12
    assert sp.latest() == 24.0


def test_history_is_shared_across_size_modes():
    """Source-owned history must survive SizeMode/mode swaps (design §7.3)."""
    src = _Dummy()
    src.push_sample(0, "util", 0.25)
    src.push_sample(0, "util", 0.50)
    # Simulate a SizeMode swap: widget is reconstructed but source is the same.
    sp = src.history(0, "util")
    assert len(sp) == 2
    assert sp.latest() == 0.50


def test_history_keyed_by_chip_and_metric():
    src = _Dummy()
    src.push_sample(0, "aiclk", 1000.0)
    src.push_sample(1, "aiclk", 1100.0)
    src.push_sample(0, "power", 30.0)
    assert src.history(0, "aiclk").latest() == 1000.0
    assert src.history(1, "aiclk").latest() == 1100.0
    assert src.history(0, "power").latest() == 30.0
    # New (chip, metric) combos create empty buffers.
    assert src.history(2, "util").latest() is None


def test_full_source_populates_history(fake_chipset_single, mock_tt_umd_single_blackhole):
    """Running FullTelemetrySource.sample() must feed util/aiclk/etc into history."""
    from tt_core_viewer.telemetry.full import FullTelemetrySource

    src = FullTelemetrySource()
    src.sample(fake_chipset_single)
    # Util ring buffer should have at least one sample.
    util_sp = src.history(fake_chipset_single.chips[0].chip_id, "util")
    assert len(util_sp) >= 1


def test_live_source_populates_util_history(fake_chipset_single):
    """Running LiveTelemetrySource.sample() must feed util history."""
    from tt_core_viewer.telemetry.live import LiveTelemetrySource

    src = LiveTelemetrySource(sample_interval_us=0)
    src.sample(fake_chipset_single)
    util_sp = src.history(fake_chipset_single.chips[0].chip_id, "util")
    assert len(util_sp) == 1

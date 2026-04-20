"""CLI argument parsing and validation tests."""

from __future__ import annotations

import pytest

from tt_core_viewer import __version__, cli
from tt_core_viewer.model import Mode


def test_build_parser_accepts_full_mode():
    config = cli.parse_and_validate(["--mode", "full"])
    assert config.mode == Mode.FULL
    assert config.arch is None
    assert config.refresh_rate == 1.0
    assert config.layout == "tile"
    assert config.log_level == "info"


def test_missing_mode_errors(capsys):
    with pytest.raises(SystemExit):
        cli.parse_and_validate([])
    err = capsys.readouterr().err
    assert "--mode" in err
    for m in ("full", "profiler", "live"):
        assert m in err


def test_invalid_mode_errors(capsys):
    with pytest.raises(SystemExit):
        cli.parse_and_validate(["--mode", "banana"])
    err = capsys.readouterr().err
    assert "banana" in err


def test_refresh_rate_must_be_positive(capsys):
    with pytest.raises(SystemExit):
        cli.parse_and_validate(["--mode", "full", "--refresh-rate", "0"])
    err = capsys.readouterr().err
    assert "refresh-rate" in err


def test_refresh_rate_negative_errors(capsys):
    with pytest.raises(SystemExit):
        cli.parse_and_validate(["--mode", "full", "--refresh-rate", "-0.1"])


def test_arch_optional():
    c = cli.parse_and_validate(["--mode", "full", "--arch", "blackhole"])
    assert c.arch == "blackhole"


def test_arch_invalid_errors(capsys):
    with pytest.raises(SystemExit):
        cli.parse_and_validate(["--mode", "full", "--arch", "quasar"])


def test_log_level_debug():
    c = cli.parse_and_validate(["--mode", "full", "--log-level", "debug"])
    assert c.log_level == "debug"


def test_version_flag_exits_zero(capsys, monkeypatch):
    # Ensure detect_chipset is unavailable (no HW).
    import sys
    monkeypatch.setitem(sys.modules, "tt_umd", None)
    rc = cli.main(["--version"])
    out = capsys.readouterr().out
    assert rc == 0
    assert __version__ in out


def test_arch_without_mode_still_requires_mode(capsys):
    """AC-2: running tt-core-viewer --arch blackhole --refresh-rate 0.1 must error on missing --mode."""
    with pytest.raises(SystemExit):
        cli.parse_and_validate(["--arch", "blackhole", "--refresh-rate", "0.1"])
    err = capsys.readouterr().err
    assert "--mode" in err


def test_layout_only_tile():
    with pytest.raises(SystemExit):
        cli.parse_and_validate(["--mode", "full", "--layout", "hex"])

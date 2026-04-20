"""Shared fixtures for tt-core-viewer tests.

Provides mocks for `tt_umd`, `pyluwen`, and `ttnn` so tests run with zero
hardware and zero external dependencies beyond pytest.
"""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

from tt_core_viewer.model import (
    Arch,
    Cell,
    CellStatus,
    Chip,
    ChipSet,
    Grid,
    TensixCore,
    Topology,
)


def _install_empty_pyluwen(monkeypatch) -> types.ModuleType:
    """Install a stub pyluwen whose `detect_chips()` returns []. Used so the
    tt_umd fallback path is exercised by legacy tests (pyluwen-first would
    otherwise find the real machine's chips or raise).
    """
    mod = types.ModuleType("pyluwen")
    mod.detect_chips = lambda: []  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyluwen", mod)
    return mod


@pytest.fixture(autouse=True)
def _default_no_pyluwen(monkeypatch):
    """By default, mock pyluwen to return 0 chips so tests exercise the
    tt_umd path deterministically. Individual tests that want real or custom
    pyluwen behavior can override `sys.modules['pyluwen']` themselves.
    """
    _install_empty_pyluwen(monkeypatch)
    yield

# ---------------------------------------------------------------------------
# Mock tt_umd module
# ---------------------------------------------------------------------------


def _make_mock_tt_umd(
    *,
    device_ids: list[int] | None = None,
    arch: str = "BLACKHOLE",
    board_type: str = "p150a",
    reset_state: int = 0x1F,
):
    """Build a fake tt_umd module with the minimum surface we use."""
    mod = types.ModuleType("tt_umd")

    device_ids = device_ids if device_ids is not None else [0]

    class _FakeCore:
        def __init__(self, x: int, y: int) -> None:
            self.x = x
            self.y = y

    class _FakeSocDescriptor:
        def __init__(self, dev):
            self._dev = dev

        def get_cores(self, core_type, system=None):
            # small 3x3 active grid for tests
            return [_FakeCore(x, y) for y in range(3) for x in range(3)]

        def get_harvested_cores(self, core_type):
            return [_FakeCore(0, 2)]

        def translate_coord(self, core, system):
            return core

    class _FakeTTDevice:
        def __init__(self, device_id: int):
            self.device_id = device_id
            self.noc_write32 = MagicMock()
            self.noc_read32 = MagicMock(return_value=100)

        @classmethod
        def create(cls, device_id):
            return cls(device_id)

        def get_board_type(self):
            return board_type

        def get_arch(self):
            return arch

        def get_pci_bdf(self):
            return f"0000:00:{self.device_id:02d}.0"

        def get_risc_reset_state(self, core_x, core_y):
            return reset_state

        def set_power_state(self, on: bool):
            return None

    class _FakePCIDevice:
        @staticmethod
        def enumerate_devices():
            return list(device_ids)

    class _CoordSystem:
        TRANSLATED = "TRANSLATED"
        LOGICAL = "LOGICAL"
        NOC0 = "NOC0"

    class _CoreType:
        TENSIX = "TENSIX"

    class _TelemetryTag:
        BOARD_TEMP = "BOARD_TEMP"

    class _SmBusArcTelemetryReader:
        def __init__(self, dev):
            self._dev = dev

        def read_entry(self, tag):
            return 42

    mod.PCIDevice = _FakePCIDevice
    mod.TTDevice = _FakeTTDevice
    mod.SocDescriptor = _FakeSocDescriptor
    mod.CoreType = _CoreType
    mod.CoordSystem = _CoordSystem
    mod.TelemetryTag = _TelemetryTag
    mod.SmBusArcTelemetryReader = _SmBusArcTelemetryReader

    # Wormhole submodule
    wh = types.ModuleType("tt_umd.wormhole")
    wh.SmBusArcTelemetryReader = _SmBusArcTelemetryReader
    mod.wormhole = wh

    return mod


@pytest.fixture
def mock_tt_umd_single_blackhole(monkeypatch):
    """Register a mock tt_umd with 1 blackhole p150a device."""
    mod = _make_mock_tt_umd(device_ids=[0], arch="BLACKHOLE", board_type="p150a")
    monkeypatch.setitem(sys.modules, "tt_umd", mod)
    monkeypatch.setitem(sys.modules, "tt_umd.wormhole", mod.wormhole)
    return mod


@pytest.fixture
def mock_tt_umd_dual_p300(monkeypatch):
    """4 blackhole p300 chips."""
    mod = _make_mock_tt_umd(device_ids=[0, 1, 2, 3], arch="BLACKHOLE", board_type="p300a")
    monkeypatch.setitem(sys.modules, "tt_umd", mod)
    monkeypatch.setitem(sys.modules, "tt_umd.wormhole", mod.wormhole)
    return mod


@pytest.fixture
def mock_tt_umd_octo(monkeypatch):
    mod = _make_mock_tt_umd(device_ids=list(range(8)), arch="BLACKHOLE", board_type="p150a")
    monkeypatch.setitem(sys.modules, "tt_umd", mod)
    monkeypatch.setitem(sys.modules, "tt_umd.wormhole", mod.wormhole)
    return mod


@pytest.fixture
def mock_tt_umd_wormhole(monkeypatch):
    mod = _make_mock_tt_umd(device_ids=[0], arch="WORMHOLE", board_type="p150a")
    monkeypatch.setitem(sys.modules, "tt_umd", mod)
    monkeypatch.setitem(sys.modules, "tt_umd.wormhole", mod.wormhole)
    return mod


@pytest.fixture
def mock_tt_umd_busy(monkeypatch):
    """1 blackhole device whose cores are NOT in reset (busy)."""
    mod = _make_mock_tt_umd(
        device_ids=[0], arch="BLACKHOLE", board_type="p150a", reset_state=0
    )
    monkeypatch.setitem(sys.modules, "tt_umd", mod)
    monkeypatch.setitem(sys.modules, "tt_umd.wormhole", mod.wormhole)
    return mod


@pytest.fixture
def no_tt_umd(monkeypatch):
    """Ensure BOTH `import tt_umd` and `import pyluwen` raise ImportError so
    detect_chipset() has no backend to try.
    """
    monkeypatch.setitem(sys.modules, "tt_umd", None)
    monkeypatch.setitem(sys.modules, "pyluwen", None)


@pytest.fixture
def no_ttnn(monkeypatch):
    monkeypatch.setitem(sys.modules, "ttnn", None)


def _make_mock_pyluwen_chip(
    *,
    device_id: int,
    board_id: int,
    bdf: str,
    is_blackhole: bool = True,
):
    """Build a fake pyluwen PciChip with enough surface for detection + telemetry."""
    chip = MagicMock()
    chip.get_pci_bdf = MagicMock(return_value=bdf)
    chip.board_id = MagicMock(return_value=board_id)
    chip.noc_read32 = MagicMock(return_value=0)
    chip.noc_write32 = MagicMock()
    chip.set_power_state = MagicMock()

    # Telemetry object with pyluwen-style attributes.
    tlm = MagicMock()
    tlm.aiclk = 800
    tlm.asic_temperature = 2992586
    tlm.tdp = 31
    tlm.tdc = 43
    tlm.vcore = 740
    tlm.board_temperature = 0
    tlm.input_power = 165
    # Harvesting / IO / DRAM telemetry. Defaults assume nothing harvested.
    tlm.tensix_enabled_col = 0x3FFF if is_blackhole else 0xFF
    tlm.enabled_gddr = 0xFF
    tlm.max_gddr_temp = 46
    tlm.gddr_uncorr_errs = 0
    tlm.enabled_pcie = 4
    tlm.pcie_status = 0
    chip.get_telemetry = MagicMock(return_value=tlm)

    if is_blackhole:
        bh = MagicMock()
        bh.noc_read32 = chip.noc_read32
        bh.noc_write32 = chip.noc_write32
        bh.pci_board_type = MagicMock(return_value=70)
        bh.get_telemetry = chip.get_telemetry
        chip.as_bh = MagicMock(return_value=bh)
        chip.as_wh = MagicMock(return_value=None)
    else:
        wh = MagicMock()
        wh.noc_read32 = chip.noc_read32
        wh.noc_write32 = chip.noc_write32
        chip.as_bh = MagicMock(return_value=None)
        chip.as_wh = MagicMock(return_value=wh)

    return chip


@pytest.fixture
def mock_pyluwen_dual_p300(monkeypatch):
    """4 Blackhole chips across 2 p300 cards (2 chips per board_id)."""
    chips = [
        _make_mock_pyluwen_chip(
            device_id=0, board_id=0xAAAA_1111, bdf="0000:01:00.0", is_blackhole=True
        ),
        _make_mock_pyluwen_chip(
            device_id=1, board_id=0xAAAA_1111, bdf="0000:02:00.0", is_blackhole=True
        ),
        _make_mock_pyluwen_chip(
            device_id=2, board_id=0xBBBB_2222, bdf="0000:03:00.0", is_blackhole=True
        ),
        _make_mock_pyluwen_chip(
            device_id=3, board_id=0xBBBB_2222, bdf="0000:04:00.0", is_blackhole=True
        ),
    ]
    mod = types.ModuleType("pyluwen")
    mod.detect_chips = lambda _chips=chips: list(_chips)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyluwen", mod)
    return mod, chips


@pytest.fixture
def mock_pyluwen_single_p150a(monkeypatch):
    """1 Blackhole chip (SINGLE_P150A topology)."""
    chips = [
        _make_mock_pyluwen_chip(
            device_id=0, board_id=0xCCCC_3333, bdf="0000:01:00.0", is_blackhole=True
        ),
    ]
    mod = types.ModuleType("pyluwen")
    mod.detect_chips = lambda _chips=chips: list(_chips)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyluwen", mod)
    return mod, chips


@pytest.fixture
def fake_chip_blackhole():
    """A minimal Chip with a 3x3 ACTIVE region inside a 17x12 grid."""
    grid = Grid.empty(rows=12, cols=17)
    for y in range(3):
        for x in range(3):
            grid.cells[y][x] = Cell(
                row=y,
                col=x,
                core=TensixCore(
                    logical_coord=(x, y),
                    noc0_coord=(x, y),
                    translated_coord=(x, y),
                ),
                status=CellStatus.ACTIVE,
            )
    tt_device = MagicMock()
    tt_device.get_risc_reset_state = MagicMock(return_value=0x1F)
    tt_device.noc_write32 = MagicMock()
    tt_device.noc_read32 = MagicMock(return_value=100)
    return Chip(
        chip_id=0,
        board_type="p150a",
        arch=Arch.BLACKHOLE,
        pci_bdf="0000:00:00.0",
        tt_device=tt_device,
        soc_descriptor=None,
        grid=grid,
    )


@pytest.fixture
def fake_chipset_single(fake_chip_blackhole):
    return ChipSet(
        topology=Topology.SINGLE_P150A,
        chips=[fake_chip_blackhole],
        arch=Arch.BLACKHOLE,
    )

"""Domain model for tt-core-viewer.

All dataclasses and enums live here. No hardware imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from tt_core_viewer.constants import CHIP_COUNT_BY_TOPOLOGY


class Mode(str, Enum):
    """Telemetry/sampling mode."""

    FULL = "full"
    PROFILER = "profiler"
    LIVE = "live"


class SizeMode(str, Enum):
    """Display density mode picked by the render gate (design §7.2).

    REGULAR : 2-char cells, 4-row telemetry strip, full rulers.
    COMPACT : 1-char cells, 1-line telemetry strip, row labels on even rows.
    MICRO   : 1-char cells, no rulers, no telemetry strip (8xp150a fallback).
    """

    REGULAR = "regular"
    COMPACT = "compact"
    MICRO = "micro"


class Arch(str, Enum):
    """Tensix arch family."""

    BLACKHOLE = "BLACKHOLE"
    WORMHOLE = "WORMHOLE"


class Topology(str, Enum):
    """Supported multi-chip topologies."""

    SINGLE_P150A = "SINGLE_P150A"
    DUAL_P300 = "DUAL_P300"      # 2 x p300 cards, each hosting 2 Blackhole chips = 4 chips.
    OCTO_P150A = "OCTO_P150A"

    @property
    def chip_count(self) -> int:
        return CHIP_COUNT_BY_TOPOLOGY[self.value]


class CellStatus(str, Enum):
    """Per-cell render status.

    The physical chip grid isn't all Tensix compute: rows 0-1 on Blackhole
    (and rows 0/6 on Wormhole) carry ARC MCU, PCIe controllers, DRAM bank
    cells, ETH lanes, and plain routers. Surfacing them with distinct status
    values lets the viewer label and color each by function.
    """

    ACTIVE = "ACTIVE"
    HARVESTED = "HARVESTED"
    NON_TENSIX = "NON_TENSIX"           # unclassified / empty cell
    BUSY_SKIPPED = "BUSY_SKIPPED"       # live-mode: core running a kernel; skipped to avoid corruption.
    ARC = "ARC"                         # ARC management MCU
    PCIE = "PCIE"                       # PCIe controller
    DRAM = "DRAM"                       # DRAM (GDDR/HBM) bank
    ETH = "ETH"                         # Ethernet lane (Wormhole)
    ROUTER = "ROUTER"                   # NoC router (no compute, no memory)


@dataclass
class CellMetric:
    """Per-cell utilization metric.

    sram_pct is always None in V1 (no allocator-level API surface).
    """

    overall_pct: float = 0.0
    fpu_pct: float | None = None
    sfpu_pct: float | None = None
    sram_pct: float | None = None


@dataclass
class TensixCore:
    """Per-core coordinate bundle."""

    logical_coord: tuple[int, int]
    noc0_coord: tuple[int, int]
    translated_coord: tuple[int, int]


@dataclass
class Cell:
    """Single grid cell."""

    row: int
    col: int
    core: TensixCore | None = None
    status: CellStatus = CellStatus.NON_TENSIX
    metric: CellMetric | None = None


@dataclass
class Grid:
    """2D cell grid for a single chip."""

    rows: int
    cols: int
    cells: list[list[Cell]]

    @classmethod
    def empty(cls, rows: int, cols: int) -> Grid:
        cells = [
            [Cell(row=r, col=c, status=CellStatus.NON_TENSIX) for c in range(cols)]
            for r in range(rows)
        ]
        return cls(rows=rows, cols=cols, cells=cells)


@dataclass
class Chip:
    """A single physical Tensix chip."""

    chip_id: int
    board_type: str
    arch: Arch
    pci_bdf: str
    tt_device: Any = None           # tt_umd.TTDevice (not typed here to keep model HW-free)
    soc_descriptor: Any = None      # tt_umd.SocDescriptor
    grid: Grid = field(default_factory=lambda: Grid.empty(0, 0))
    # Populated each tick by FullTelemetrySource; consumed by the chip-panel
    # header renderer. Attribute lives on the dataclass (not monkey-patched)
    # so type checkers can see it.
    _board_telemetry: Any = None
    # Set by pyluwen-detection path for board-letter (A/B) disambiguation.
    _pyluwen_board_id: Any = None


@dataclass
class ChipSet:
    """Detected chipset. All chips must share arch; count must match topology."""

    topology: Topology
    chips: list[Chip]
    arch: Arch

    def __post_init__(self) -> None:
        expected = self.topology.chip_count
        if len(self.chips) != expected:
            raise ValueError(
                f"Topology {self.topology.value} expects {expected} chips, "
                f"got {len(self.chips)}"
            )
        archs = {c.arch for c in self.chips}
        if len(archs) > 1:
            raise ValueError(f"Mixed architectures detected: {archs}")


@dataclass
class RenderGate:
    """Computed dimensions for render-gate decision."""

    min_cols: int
    min_rows: int
    terminal_cols: int
    terminal_rows: int


@dataclass
class GateResult:
    """Result of render gate check."""

    passed: bool
    message: str | None = None
    cell_width: int = 2  # 2 if 2-char cells fit, 1 if degraded.
    size_mode: SizeMode = SizeMode.REGULAR
    # Shortfall in cols/rows when passed=False (0 when that dim is OK).
    short_cols: int = 0
    short_rows: int = 0
    # Minimum required dims for the chosen (or largest attempted) size mode.
    required_cols: int = 0
    required_rows: int = 0
    # Terminal dims actually observed.
    terminal_cols: int = 0
    terminal_rows: int = 0
    # True when OCTO_P150A must stack into 2 rows of 4 to fit.
    stack_two_rows: bool = False

"""Chip detection and topology classification.

Primary path: `pyluwen.detect_chips()` (works on firmware versions beyond what
`tt_umd` was tested against). Fallback: `tt_umd.TTDevice.create()` +
`SocDescriptor`. All HW imports are deferred to function scope and wrapped in
try/except so that `--help`/`--version` work on machines without drivers.
"""

from __future__ import annotations

from typing import Any

from tt_core_viewer.constants import (
    BLACKHOLE_ARC_COORDS,
    BLACKHOLE_DRAM_COLS,
    BLACKHOLE_PCIE_COORDS,
    BOARD_TYPE_MAP,
    CHIP_COUNT_BY_TOPOLOGY,
    GRID_SIZES,
    SUPPORTED_DEBUG_REG_ARCHES,
    WORMHOLE_DRAM_COLS,
    WORMHOLE_ETH_ROWS,
)
from tt_core_viewer.logging_setup import get_logger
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

logger = get_logger()


class NoDevicesFoundError(RuntimeError):
    """No Tenstorrent devices or drivers present."""


class UnsupportedTopologyError(RuntimeError):
    """Detected chip count / board-type combination is not supported."""


class ArchMismatchError(RuntimeError):
    """User-supplied --arch does not match detected hardware."""


class UnsupportedArchError(RuntimeError):
    """Arch is not in SUPPORTED_DEBUG_REG_ARCHES (e.g. Quasar)."""


# Hardcoded Tensix core grids (sourced from tt-metal/tt_metal/soc_descriptors/*.yaml).
# Format: (col, row) in NOC0 coordinates. Used when SocDescriptor is unavailable
# because the tt_umd path crashes on firmware newer than 19.5.0.
_TENSIX_COLS_BLACKHOLE = set(range(1, 8)) | set(range(10, 17))  # 1-7, 10-16
_TENSIX_ROWS_BLACKHOLE = set(range(2, 12))                      # 2-11

_TENSIX_COLS_WORMHOLE = set(range(1, 5)) | set(range(6, 10))    # 1-4, 6-9
_TENSIX_ROWS_WORMHOLE = set(range(1, 6)) | set(range(7, 12))    # 1-5, 7-11


def _import_tt_umd() -> Any:
    """Lazy-import tt_umd, translating ImportError into NoDevicesFoundError."""
    try:
        import tt_umd  # type: ignore
    except ImportError as e:
        raise NoDevicesFoundError(
            "tt_umd is not installed; install tt-core-viewer[hardware] or "
            "tt-umd>=0.9.4 to enable device detection."
        ) from e
    return tt_umd


def _import_pyluwen() -> Any | None:
    """Optional pyluwen import for fallback board-type detection."""
    try:
        import pyluwen  # type: ignore
    except ImportError:
        return None
    return pyluwen


def _normalize_board_type(raw: str) -> str | None:
    """Normalize a raw board-type string via BOARD_TYPE_MAP. Returns None if unknown."""
    if not raw:
        return None
    return BOARD_TYPE_MAP.get(raw.strip().lower())


def _pyluwen_fallback_board(device_id: int) -> str | None:
    """Try pyluwen.PciChip for board-type fallback. Returns normalized type or None."""
    pyluwen = _import_pyluwen()
    if pyluwen is None:
        return None
    try:
        chip = pyluwen.PciChip(device_id)
        raw = getattr(chip, "board_type", None) or getattr(chip, "get_board_type", lambda: None)()
        logger.warning("pyluwen fallback used for device %d (raw=%r)", device_id, raw)
        return _normalize_board_type(str(raw)) if raw else None
    except Exception as e:  # pragma: no cover - depends on HW
        logger.warning("pyluwen fallback failed for device %d: %s", device_id, e)
        return None


def classify_topology(chips: list[Chip]) -> Topology:
    """Map {count, normalized_board_types} -> Topology.

    Raises UnsupportedTopologyError on any unrecognized combination.
    """
    count = len(chips)
    families = {c.board_type for c in chips}

    if count == 1 and families == {"p150a"}:
        return Topology.SINGLE_P150A
    if count == 4 and families == {"p300"}:
        return Topology.DUAL_P300
    if count == CHIP_COUNT_BY_TOPOLOGY["OCTO_P150A"] and families == {"p150a"}:
        return Topology.OCTO_P150A

    raise UnsupportedTopologyError(
        f"Unsupported topology: count={count} board_types={families}. "
        f"Supported: SINGLE_P150A (1 x p150a), DUAL_P300 (4 x p300), OCTO_P150A (8 x p150a)."
    )


def validate_arch_guard(arch: Arch) -> None:
    """Raise if arch is not in SUPPORTED_DEBUG_REG_ARCHES (used by live mode)."""
    if arch.value not in SUPPORTED_DEBUG_REG_ARCHES:
        raise UnsupportedArchError(
            f"Live mode not supported on {arch.value} -- debug register base unknown."
        )


def _arch_from_raw(raw: str) -> Arch:
    """Convert a raw arch string from tt_umd into our Arch enum."""
    upper = raw.strip().upper()
    if "BLACKHOLE" in upper:
        return Arch.BLACKHOLE
    if "WORMHOLE" in upper:
        return Arch.WORMHOLE
    # Quasar or other future arch: caller will raise UnsupportedArchError via validate_arch_guard.
    raise UnsupportedArchError(f"Unknown/unsupported arch: {raw}")


def _build_static_tensix_grid(
    arch: Arch,
    tensix_enabled_col_mask: int | None = None,
) -> Grid:
    """Build a Grid with every cell classified by function.

    Classification precedence per cell:
      1. ARC (Blackhole (8, 0))
      2. PCIE (Blackhole (2, 0) / (11, 0))
      3. DRAM (whole columns on BH: 0, 9; on WH: 0)
      4. ETH (Wormhole rows 0 and 6)
      5. ACTIVE / HARVESTED (Tensix core, harvested via ``tensix_enabled_col_mask``)
      6. ROUTER (everything else -- NoC routers, unused cells)

    ``tensix_enabled_col_mask`` (Blackhole): bit N set means the Nth *logical*
    Tensix column is enabled. Columns with their bit clear become HARVESTED.
    """
    cols, rows = GRID_SIZES[arch.value]
    grid = Grid.empty(rows=rows, cols=cols)

    if arch == Arch.BLACKHOLE:
        tensix_cols, tensix_rows = _TENSIX_COLS_BLACKHOLE, _TENSIX_ROWS_BLACKHOLE
        arc_coords = BLACKHOLE_ARC_COORDS
        pcie_coords = BLACKHOLE_PCIE_COORDS
        dram_cols = BLACKHOLE_DRAM_COLS
        eth_rows: set[int] = set()
        # Stable logical ordering for the tensix_enabled_col mask: cols 1-7
        # then 10-16 (matches pyluwen's bit layout).
        tensix_cols_ordered = sorted(tensix_cols)
    elif arch == Arch.WORMHOLE:
        tensix_cols, tensix_rows = _TENSIX_COLS_WORMHOLE, _TENSIX_ROWS_WORMHOLE
        arc_coords = set()
        pcie_coords = set()
        dram_cols = WORMHOLE_DRAM_COLS
        eth_rows = WORMHOLE_ETH_ROWS
        tensix_cols_ordered = sorted(tensix_cols)
    else:  # pragma: no cover - defensive
        return grid

    harvested_noc_cols: set[int] = set()
    if arch == Arch.BLACKHOLE and tensix_enabled_col_mask is not None:
        for logical_idx, noc_col in enumerate(tensix_cols_ordered):
            if not (tensix_enabled_col_mask >> logical_idx) & 1:
                harvested_noc_cols.add(noc_col)

    for row in range(rows):
        for col in range(cols):
            coord = (col, row)
            if coord in arc_coords:
                grid.cells[row][col] = Cell(row=row, col=col, status=CellStatus.ARC)
            elif coord in pcie_coords:
                grid.cells[row][col] = Cell(row=row, col=col, status=CellStatus.PCIE)
            elif col in dram_cols:
                grid.cells[row][col] = Cell(row=row, col=col, status=CellStatus.DRAM)
            elif row in eth_rows:
                grid.cells[row][col] = Cell(row=row, col=col, status=CellStatus.ETH)
            elif col in tensix_cols and row in tensix_rows:
                if col in harvested_noc_cols:
                    grid.cells[row][col] = Cell(
                        row=row, col=col, core=None, status=CellStatus.HARVESTED,
                    )
                else:
                    grid.cells[row][col] = Cell(
                        row=row, col=col,
                        core=TensixCore(
                            logical_coord=(col, row),
                            noc0_coord=(col, row),
                            translated_coord=(col, row),
                        ),
                        status=CellStatus.ACTIVE,
                    )
            else:
                grid.cells[row][col] = Cell(row=row, col=col, status=CellStatus.ROUTER)
    return grid


def _build_grid_from_soc_descriptor(soc_desc: Any, arch: Arch) -> Grid:
    """Build a Grid from a SocDescriptor.

    Uses soc_desc.get_cores(CoreType.TENSIX) for active cores and
    soc_desc.get_harvested_cores(CoreType.TENSIX) for harvested cores.

    Grid dimensions come from GRID_SIZES; this ensures a stable render even if
    the SocDescriptor is partially populated.
    """
    cols, rows = GRID_SIZES[arch.value]
    grid = Grid.empty(rows=rows, cols=cols)

    tt_umd = _import_tt_umd()
    CoreType = getattr(tt_umd, "CoreType", None)
    CoordSystem = getattr(tt_umd, "CoordSystem", None)

    tensix_type = getattr(CoreType, "TENSIX", "TENSIX") if CoreType is not None else "TENSIX"
    translated = getattr(CoordSystem, "TRANSLATED", "TRANSLATED") if CoordSystem is not None else "TRANSLATED"
    logical = getattr(CoordSystem, "LOGICAL", "LOGICAL") if CoordSystem is not None else "LOGICAL"
    noc0 = getattr(CoordSystem, "NOC0", "NOC0") if CoordSystem is not None else "NOC0"

    try:
        active_cores = list(soc_desc.get_cores(tensix_type, logical))
    except Exception:
        active_cores = []
    try:
        harvested_cores = list(soc_desc.get_harvested_cores(tensix_type))
    except Exception:
        harvested_cores = []

    def _get_coord(core: Any, system: Any) -> tuple[int, int]:
        # Tries several shapes: obj with .x/.y, tuple, or translate method.
        if hasattr(soc_desc, "translate_coord"):
            try:
                t = soc_desc.translate_coord(core, system)
                return (int(getattr(t, "x", t[0])), int(getattr(t, "y", t[1])))
            except Exception:
                pass
        try:
            return (int(core.x), int(core.y))
        except Exception:
            return (int(core[0]), int(core[1]))

    for core in active_cores:
        lc = _get_coord(core, logical)
        nc = _get_coord(core, noc0)
        tc = _get_coord(core, translated)
        col, row = lc[0], lc[1]
        if 0 <= row < rows and 0 <= col < cols:
            grid.cells[row][col] = Cell(
                row=row,
                col=col,
                core=TensixCore(logical_coord=lc, noc0_coord=nc, translated_coord=tc),
                status=CellStatus.ACTIVE,
            )

    for core in harvested_cores:
        lc = _get_coord(core, logical)
        col, row = lc[0], lc[1]
        if 0 <= row < rows and 0 <= col < cols:
            grid.cells[row][col] = Cell(
                row=row,
                col=col,
                core=None,
                status=CellStatus.HARVESTED,
            )

    return grid


def _detect_via_pyluwen() -> list[Chip]:
    """Enumerate chips via pyluwen.detect_chips().

    Returns a list of Chip objects with tt_device = pyluwen handle and
    soc_descriptor = None (grids built from hardcoded Tensix layouts).

    Raises NoDevicesFoundError if pyluwen is unavailable, returns no chips,
    or if chip construction fails.
    """
    pyluwen = _import_pyluwen()
    if pyluwen is None:
        raise NoDevicesFoundError("pyluwen is not installed")

    try:
        raw_chips = list(pyluwen.detect_chips())
    except Exception as e:
        raise NoDevicesFoundError(f"pyluwen.detect_chips() failed: {e}") from e

    if not raw_chips:
        raise NoDevicesFoundError("pyluwen.detect_chips() returned no chips")

    chips: list[Chip] = []
    for device_id, raw in enumerate(raw_chips):
        # Arch via as_bh / as_wh.
        try:
            bh = raw.as_bh()
        except Exception:
            bh = None
        try:
            wh = raw.as_wh()
        except Exception:
            wh = None

        if bh is not None:
            chip_arch = Arch.BLACKHOLE
        elif wh is not None:
            chip_arch = Arch.WORMHOLE
        else:
            raise UnsupportedArchError(
                f"pyluwen chip {device_id} is neither Blackhole nor Wormhole"
            )

        # board_id is a callable on PciChip.
        try:
            board_id = int(raw.board_id())
        except Exception as e:
            raise NoDevicesFoundError(
                f"pyluwen chip {device_id}: board_id() failed: {e}"
            ) from e

        try:
            pci_bdf = str(raw.get_pci_bdf())
        except Exception:
            pci_bdf = f"device:{device_id}"

        # Read tensix_enabled_col bitmask from telemetry so we can mark
        # harvested columns. Best-effort -- if telemetry isn't readable the
        # grid stays fully ACTIVE.
        tensix_col_mask: int | None = None
        try:
            tlm = raw.get_telemetry()
            val = getattr(tlm, "tensix_enabled_col", None)
            if val is not None:
                tensix_col_mask = int(val)
        except Exception as e:
            logger.debug("get_telemetry failed for chip %d: %s", device_id, e)

        # board_type is filled in after grouping by board_id (see _classify_pyluwen_chips).
        grid = _build_static_tensix_grid(chip_arch, tensix_enabled_col_mask=tensix_col_mask)
        chip = Chip(
            chip_id=device_id,
            board_type="",  # placeholder; set by _classify_pyluwen_chips
            arch=chip_arch,
            pci_bdf=pci_bdf,
            tt_device=raw,
            soc_descriptor=None,
            grid=grid,
        )
        # Stash the raw board_id so topology classification can group.
        chip._pyluwen_board_id = board_id  # type: ignore[attr-defined]
        chips.append(chip)

    return chips


def _classify_pyluwen_topology(chips: list[Chip]) -> Topology:
    """Classify topology for pyluwen-detected chips.

    Grouping by board_id:
      - 1 chip, 1 unique board_id  -> SINGLE_P150A (p150a has 1 chip per card)
      - 4 chips, 2 unique board_ids (2 chips per id) -> DUAL_P300 (2 p300 cards * 2 chips)
      - 8 chips, 8 unique board_ids -> OCTO_P150A (8 p150a cards * 1 chip)

    Side effect: mutates chip.board_type on each chip.
    """
    board_ids = [getattr(c, "_pyluwen_board_id", None) for c in chips]
    unique_boards = {bid for bid in board_ids if bid is not None}
    count = len(chips)

    # Count chips per board_id (dict of board_id -> count).
    per_board: dict[int, int] = {}
    for bid in board_ids:
        if bid is None:
            continue
        per_board[bid] = per_board.get(bid, 0) + 1

    chips_per_board = set(per_board.values())

    if count == 1 and len(unique_boards) == 1:
        topology = Topology.SINGLE_P150A
        family = "p150a"
    elif count == 4 and len(unique_boards) == 2 and chips_per_board == {2}:
        topology = Topology.DUAL_P300
        family = "p300"
    elif count == 8 and len(unique_boards) == 8:
        topology = Topology.OCTO_P150A
        family = "p150a"
    else:
        raise UnsupportedTopologyError(
            f"Unsupported pyluwen topology: count={count} unique_boards={len(unique_boards)} "
            f"chips_per_board={chips_per_board}. "
            f"Supported: 1/p150a, 4 across 2 p300s (2 each), 8 p150a."
        )

    for c in chips:
        c.board_type = family
    return topology


def _detect_via_tt_umd() -> tuple[list[Chip], Arch]:
    """Legacy tt_umd detection path. Raises on any failure.

    Returns (chips, arch). Caller is responsible for classify_topology() + ChipSet.
    """
    tt_umd = _import_tt_umd()

    PCIDevice = getattr(tt_umd, "PCIDevice", None)
    TTDevice = getattr(tt_umd, "TTDevice", None)
    SocDescriptor = getattr(tt_umd, "SocDescriptor", None)
    if PCIDevice is None or TTDevice is None or SocDescriptor is None:
        raise NoDevicesFoundError(
            "tt_umd bindings missing PCIDevice/TTDevice/SocDescriptor; "
            "incompatible tt-umd version."
        )

    try:
        device_ids = list(PCIDevice.enumerate_devices())
    except Exception as e:
        raise NoDevicesFoundError(f"PCIDevice.enumerate_devices failed: {e}") from e

    if not device_ids:
        raise NoDevicesFoundError("No Tenstorrent PCI devices found.")

    chips: list[Chip] = []
    arch: Arch | None = None

    for device_id in device_ids:
        try:
            tt_device = TTDevice.create(device_id)
        except Exception as e:
            raise NoDevicesFoundError(
                f"TTDevice.create({device_id}) failed: {e}"
            ) from e

        # Board type
        raw_board = None
        try:
            raw_board = tt_device.get_board_type()
        except Exception as e:
            logger.warning("TTDevice.get_board_type() failed for device %d: %s", device_id, e)

        board_family = _normalize_board_type(str(raw_board)) if raw_board else None
        if board_family is None:
            board_family = _pyluwen_fallback_board(device_id)
        if board_family is None:
            raise UnsupportedTopologyError(
                f"Device {device_id} returned unrecognized board_type={raw_board!r}."
            )

        # Arch
        try:
            raw_arch = tt_device.get_arch()
        except AttributeError:
            raw_arch = getattr(tt_device, "arch", None)
        except Exception as e:
            raise NoDevicesFoundError(
                f"TTDevice.get_arch() failed for device {device_id}: {e}"
            ) from e
        if raw_arch is None:
            raise NoDevicesFoundError(f"Could not determine arch for device {device_id}.")
        chip_arch = _arch_from_raw(str(raw_arch))

        if arch is None:
            arch = chip_arch
        elif arch != chip_arch:
            raise UnsupportedTopologyError(
                f"Mixed architectures detected: {arch.value} and {chip_arch.value}."
            )

        # SocDescriptor
        try:
            soc_desc = SocDescriptor(tt_device)
        except Exception as e:
            raise NoDevicesFoundError(
                f"SocDescriptor construction failed for device {device_id}: {e}"
            ) from e

        grid = _build_grid_from_soc_descriptor(soc_desc, chip_arch)

        # PCI BDF (best effort)
        try:
            pci_bdf = str(tt_device.get_pci_bdf())
        except Exception:
            pci_bdf = f"device:{device_id}"

        chips.append(
            Chip(
                chip_id=device_id,
                board_type=board_family,
                arch=chip_arch,
                pci_bdf=pci_bdf,
                tt_device=tt_device,
                soc_descriptor=soc_desc,
                grid=grid,
            )
        )

    if arch is None:  # pragma: no cover - defensive; unreachable if device_ids non-empty
        raise NoDevicesFoundError("No chips could be initialized.")

    return chips, arch


def detect_chipset(arch_filter: str | None = None) -> ChipSet:
    """Enumerate devices, classify topology, and build a ChipSet.

    Order of attempts:
      1. pyluwen.detect_chips() (primary; works on firmware > tt_umd-tested).
      2. tt_umd (fallback).
      3. raise NoDevicesFoundError.

    Args:
        arch_filter: If set ('blackhole' or 'wormhole'), strict-fail on mismatch.

    Raises:
        NoDevicesFoundError: both paths failed.
        ArchMismatchError: user-supplied arch conflicts with detected.
        UnsupportedTopologyError: unrecognized chip set.
    """
    chips: list[Chip] = []
    arch: Arch | None = None
    topology: Topology | None = None

    pyluwen_error: Exception | None = None
    tt_umd_error: Exception | None = None

    # Primary: pyluwen.
    try:
        chips = _detect_via_pyluwen()
        topology = _classify_pyluwen_topology(chips)
        # All chips share arch by construction in _detect_via_pyluwen (no mixed-arch cluster).
        archs = {c.arch for c in chips}
        if len(archs) > 1:
            raise UnsupportedTopologyError(
                f"Mixed architectures detected via pyluwen: {archs}"
            )
        arch = chips[0].arch
        logger.info(
            "pyluwen detected %s %s (%d chips)",
            arch.value,
            topology.value,
            len(chips),
        )
    except NoDevicesFoundError as e:
        pyluwen_error = e
        logger.info("pyluwen detection unavailable: %s; falling back to tt_umd", e)
    except (UnsupportedTopologyError, UnsupportedArchError, ArchMismatchError):
        # These are user-visible; do NOT fall through to tt_umd (it would just re-raise).
        raise

    # Fallback: tt_umd.
    if not chips:
        try:
            chips, arch = _detect_via_tt_umd()
            topology = classify_topology(chips)
        except NoDevicesFoundError as e:
            tt_umd_error = e
            # Combine both errors for the user.
            msg_parts = []
            if pyluwen_error is not None:
                msg_parts.append(f"pyluwen: {pyluwen_error}")
            msg_parts.append(f"tt_umd: {tt_umd_error}")
            raise NoDevicesFoundError(
                "No Tenstorrent devices detected. " + "; ".join(msg_parts)
            ) from e

    assert arch is not None and topology is not None  # narrowing for type checkers

    # Arch filter enforcement
    if arch_filter is not None:
        user_arch = Arch[arch_filter.upper()] if arch_filter.upper() in Arch.__members__ else None
        if user_arch is None:
            raise ArchMismatchError(
                f"--arch {arch_filter} is not a recognized arch."
            )
        if user_arch != arch:
            raise ArchMismatchError(
                f"--arch {arch_filter} specified but detected devices are "
                f"{arch.value}. Use --arch {arch.value.lower()} or omit --arch."
            )

    return ChipSet(topology=topology, chips=chips, arch=arch)

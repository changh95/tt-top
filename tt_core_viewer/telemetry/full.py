"""Full (non-invasive) telemetry source.

Primary path: `pyluwen.PciChip.get_telemetry()` returns a Telemetry object with
`asic_temperature`, `aiclk`, `vcore`, `tdp`, `tdc`, `board_temperature`, etc.
We stash a per-chip `BoardTelemetry` snapshot on each chip as `chip._board_telemetry`
so the header can display it.

Fallback path: `tt_umd.SmBusArcTelemetryReader` (only used if the chip handle
isn't a pyluwen chip).

Full mode synthesizes per-cell utilization from `power / power_limit` so the
Tensix cells get colored by the gradient. AICLK parks at base frequency on
Tenstorrent NPUs regardless of workload, so it isn't a useful util proxy;
power tracks workload cleanly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tt_core_viewer.logging_setup import get_logger
from tt_core_viewer.model import Arch, CellMetric, CellStatus, ChipSet
from tt_core_viewer.telemetry.base import TelemetrySource

logger = get_logger()


@dataclass
class BoardTelemetry:
    """Per-chip board-level telemetry snapshot. All fields optional.

    Two distinct power readings:
      * ``power`` / ``power_limit``  -- whole-board (input_power / board_power_limit).
        This is what the PSU actually delivers and what we drive the util% from,
        because it tracks Tensix + GDDR + IO + VRM loss together.
      * ``asic_power`` / ``asic_power_limit`` -- ASIC package only (tdp / tdp_limit_max).
        Useful context but undercounts memory-heavy workloads.
    """

    aiclk: float | None = None               # MHz
    asic_temperature: float | None = None    # degrees C
    board_temperature: float | None = None   # degrees C
    vcore: float | None = None               # mV
    # Whole-board power (input_power / board_power_limit).
    power: float | None = None               # W
    power_limit: float | None = None         # W
    # ASIC-only power (tdp / tdp_limit_max).
    asic_power: float | None = None          # W
    asic_power_limit: float | None = None    # W
    current: float | None = None             # A (tdc)
    # DRAM / GDDR
    gddr_banks_enabled: int | None = None    # popcount of enabled_gddr bitmask
    gddr_banks_total: int | None = None      # bit-width (8 on Blackhole)
    gddr_max_temp: float | None = None       # degrees C
    gddr_uncorr_errs: int | None = None
    # PCIe IO
    pcie_lanes_enabled: int | None = None    # popcount of enabled_pcie
    pcie_status_ok: bool | None = None       # True iff pcie_status == 0
    # ARC MCU health (Blackhole: arc0..arc3). Convention: 0 == alive; non-zero == stuck.
    arc_healths: tuple[int, ...] | None = None


def _decode_temperature(raw: Any) -> float | None:
    """Best-effort decode of pyluwen's temperature field.

    Blackhole encodes temperature as Q16.16 fixed-point in a 32-bit register:
      temp_c = raw / 65536.0
    Values out of plausible range (< 0 or > 200C) fall through to raw.
    """
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if val > 1000:
        decoded = val / 65536.0
        if 0.0 <= decoded <= 200.0:
            return decoded
    return val


def is_pyluwen_handle(tt_device: Any) -> bool:
    """Pyluwen PciChip exposes `get_telemetry` AND `as_bh`/`as_wh`."""
    return (
        hasattr(tt_device, "get_telemetry")
        and (hasattr(tt_device, "as_bh") or hasattr(tt_device, "as_wh"))
    )


def read_pyluwen_board_telemetry(tt_device: Any) -> BoardTelemetry | None:
    """Read a pyluwen PciChip's telemetry and return a BoardTelemetry snapshot.

    Non-mutating. Used by both full mode and live mode so both flows populate
    the strip + ring buffers from the same source.
    """
    try:
        t = tt_device.get_telemetry()
    except Exception as e:
        logger.debug("pyluwen get_telemetry failed: %s", e)
        return None

    aiclk = getattr(t, "aiclk", None)
    asic_temp = _decode_temperature(getattr(t, "asic_temperature", None))
    board_temp = getattr(t, "board_temperature", None)
    vcore = getattr(t, "vcore", None)
    # Prefer whole-board power (input_power + board_power_limit) since that tracks
    # total workload (Tensix + GDDR + IO). Fall back to ASIC-only (tdp + tdp_limit_max)
    # on boards that don't expose input_power / board_power_limit.
    asic_power = getattr(t, "tdp", None)
    asic_power_limit = getattr(t, "tdp_limit_max", None)
    board_power = getattr(t, "input_power", None)
    board_power_limit = getattr(t, "board_power_limit", None)
    if board_power and board_power_limit:
        power = board_power
        power_limit = board_power_limit
    else:
        power = asic_power
        power_limit = asic_power_limit
    current = getattr(t, "tdc", None)

    gddr_mask = getattr(t, "enabled_gddr", None)
    gddr_banks_enabled = bin(int(gddr_mask)).count("1") if gddr_mask is not None else None
    gddr_banks_total = int(gddr_mask).bit_length() if gddr_mask is not None and gddr_mask else None
    if gddr_banks_total is not None and gddr_banks_enabled is not None:
        gddr_banks_total = max(gddr_banks_total, gddr_banks_enabled, 8)
    gddr_max_temp = getattr(t, "max_gddr_temp", None)
    gddr_uncorr = getattr(t, "gddr_uncorr_errs", None)

    pcie_mask = getattr(t, "enabled_pcie", None)
    pcie_lanes = bin(int(pcie_mask)).count("1") if pcie_mask is not None else None
    pcie_status_raw = getattr(t, "pcie_status", None)
    pcie_ok = (pcie_status_raw == 0) if pcie_status_raw is not None else None

    arc_healths_list: list[int] = []
    for i in range(4):
        v = getattr(t, f"arc{i}_health", None)
        if v is not None:
            try:
                arc_healths_list.append(int(v))
            except (TypeError, ValueError):
                pass

    return BoardTelemetry(
        aiclk=float(aiclk) if aiclk is not None else None,
        asic_temperature=float(asic_temp) if asic_temp is not None else None,
        board_temperature=float(board_temp) if board_temp is not None else None,
        vcore=float(vcore) if vcore is not None else None,
        power=float(power) if power is not None else None,
        power_limit=float(power_limit) if power_limit is not None else None,
        asic_power=float(asic_power) if asic_power is not None else None,
        asic_power_limit=float(asic_power_limit) if asic_power_limit is not None else None,
        current=float(current) if current is not None else None,
        gddr_banks_enabled=gddr_banks_enabled,
        gddr_banks_total=gddr_banks_total,
        gddr_max_temp=float(gddr_max_temp) if gddr_max_temp is not None else None,
        gddr_uncorr_errs=int(gddr_uncorr) if gddr_uncorr is not None else None,
        pcie_lanes_enabled=pcie_lanes,
        pcie_status_ok=pcie_ok,
        arc_healths=tuple(arc_healths_list) if arc_healths_list else None,
    )


def synthesize_chip_util(chip: Any) -> float:
    """0..1 utilization estimate for a chip from whole-board power.

    Uses pyluwen ``input_power`` against the hardcoded per-chip TDP budget
    (``CHIP_POWER_BUDGET_W[arch]`` -- 300 W on Blackhole, 160 W on Wormhole).
    We do NOT use ``board_power_limit`` because pyluwen reports the same
    value (550) on every chip of a p300, which is ambiguous between per-chip
    and per-card semantics. The hardcoded spec limit tracks reality.
    Returns 0.05 as a visibility floor when no telemetry is available.
    """
    from tt_core_viewer.constants import CHIP_POWER_BUDGET_W

    tlm = getattr(chip, "_board_telemetry", None)
    if tlm is None:
        return 0.05
    power = getattr(tlm, "power", None)
    if not power:
        return 0.05
    budget = CHIP_POWER_BUDGET_W.get(chip.arch.value)
    if not budget:
        return 0.05
    return max(0.0, min(1.0, float(power) / budget))


class FullTelemetrySource(TelemetrySource):
    """Non-invasive board-level telemetry + synthesized per-cell util."""

    is_invasive = False

    def __init__(self) -> None:
        super().__init__()
        self._readers: dict[int, Any] = {}

    def _get_reader(self, chip_id: int, tt_device: Any, arch: Arch) -> Any | None:
        """Lazy-create a tt_umd SmBusArcTelemetryReader for a chip (fallback path)."""
        if chip_id in self._readers:
            return self._readers[chip_id]
        try:
            import tt_umd  # type: ignore
        except ImportError:
            logger.error("tt_umd unavailable; full mode cannot read board telemetry")
            return None
        try:
            if arch == Arch.WORMHOLE and hasattr(tt_umd, "wormhole"):
                reader_cls = tt_umd.wormhole.SmBusArcTelemetryReader
            else:
                reader_cls = tt_umd.SmBusArcTelemetryReader
            reader = reader_cls(tt_device)
            self._readers[chip_id] = reader
            return reader
        except Exception as e:
            logger.warning(
                "SmBusArcTelemetryReader init failed for chip %d (%s): %s",
                chip_id, arch.value, e,
            )
            return None

    def sample(self, chipset: ChipSet) -> dict[int, list[CellMetric]]:
        """Populate board telemetry and paint ACTIVE cells with a synthetic util."""
        out: dict[int, list[CellMetric]] = {}
        for chip in chipset.chips:
            if is_pyluwen_handle(chip.tt_device):
                chip._board_telemetry = read_pyluwen_board_telemetry(chip.tt_device)
            else:
                # tt_umd fallback path: touch the reader to keep it alive but don't
                # attempt to translate its tags into BoardTelemetry here (V2).
                reader = self._get_reader(chip.chip_id, chip.tt_device, chip.arch)
                if reader is not None:
                    try:
                        import tt_umd  # type: ignore
                        tag = getattr(tt_umd.TelemetryTag, "BOARD_TEMP", None)
                        if tag is not None and hasattr(reader, "read_entry"):
                            reader.read_entry(tag)
                    except Exception as e:
                        logger.debug("telemetry read failed for chip %d: %s", chip.chip_id, e)
                chip._board_telemetry = None

            chip_util = synthesize_chip_util(chip)
            chip_metrics: list[CellMetric] = []
            for row in chip.grid.cells:
                for cell in row:
                    if cell.status == CellStatus.ACTIVE:
                        cell.metric = CellMetric(overall_pct=chip_util)
                        chip_metrics.append(cell.metric)
            out[chip.chip_id] = chip_metrics

            tlm = getattr(chip, "_board_telemetry", None)
            self.push_sample(chip.chip_id, "aiclk",
                             getattr(tlm, "aiclk", None) if tlm else None)
            self.push_sample(chip.chip_id, "asic_temperature",
                             getattr(tlm, "asic_temperature", None) if tlm else None)
            self.push_sample(chip.chip_id, "power",
                             getattr(tlm, "power", None) if tlm else None)
            self.push_sample(chip.chip_id, "util", chip_util)
        return out

    def estimate_scan_time_us(self, chipset: ChipSet) -> float:
        # ~1ms per chip for a single telemetry read.
        return 1000.0 * len(chipset.chips)

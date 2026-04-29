"""Static constants for tt-core-viewer.

All magic numbers, register offsets, grid sizes, and board-type mappings live here.
Sources are cited in comments for auditability.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Debug register base (Tensix core perf counters).
#
# The RISCV_DEBUG_REGS_START_ADDR is identical for Blackhole and Wormhole arches.
# Source citations:
#   tt-metal/tt_metal/hw/inc/blackhole/tensix.h:132
#   tt-metal/tt_metal/hw/inc/wormhole/tensix.h:106
# ---------------------------------------------------------------------------
RISCV_DEBUG_REGS_BASE: int = 0xFFB12000

# Performance counter register offsets from RISCV_DEBUG_REGS_BASE.
# Source: tt-metal/docs/.../performance_counters.md
PERF_CNT_OFFSETS: dict[str, int] = {
    "FPU_MODE": 0x01C,          # PERF_CNT_FPU1 (counter_sel + mode)
    "FPU_START_STOP": 0x020,    # PERF_CNT_FPU2 (start/stop bits)
    "FPU_OUT_L": 0x120,         # PERF_CNT_OUT_L_FPU  (cycles)
    "FPU_OUT_H": 0x124,         # PERF_CNT_OUT_H_FPU  (count)
    "INSTRN_OUT_L": 0x100,      # PERF_CNT_OUT_L_INSTRN_THREAD
    "INSTRN_OUT_H": 0x104,      # PERF_CNT_OUT_H_INSTRN_THREAD
}

# FPU counter selector for FPU-or-SFPU instruction count.
FPU_OR_SFPU_INSTRN_COUNTER_SEL: int = 257

# Tensix soft-reset register absolute address. Identical for Blackhole and
# Wormhole. Source citations:
#   tt-metal/.../umd/device/api/umd/device/arch/blackhole_implementation.hpp:217
#   tt-metal/.../umd/device/api/umd/device/arch/wormhole_implementation.hpp:269
RISCV_SOFT_RESET_ADDR: int = 0xFFB121B0

# Bit layout matches tt::umd::TensixSoftResetOptions. We treat a Tensix as
# "in reset" (idle, safe to sample perf counters) iff ALL 5 RISC-V cores --
# BRISC + NCRISC + TRISC0/1/2 -- are asserted in reset.
#   BRISC  = 1 << 11  = 0x00000800
#   TRISC0 = 1 << 12  = 0x00001000
#   TRISC1 = 1 << 13  = 0x00002000
#   TRISC2 = 1 << 14  = 0x00004000
#   NCRISC = 1 << 18  = 0x00040000
# Source: tt-metal/.../umd/device/api/umd/device/types/tensix_soft_reset_options.hpp
ALL_RISCS_IN_RESET_MASK: int = (1 << 11) | (1 << 12) | (1 << 13) | (1 << 14) | (1 << 18)
# Sentinel for "NOC read returned garbage / core unreachable at this coordinate".
# Real soft-reset reads have specific reserved bits clear; 0xffffffff means the
# bus came back with no responder.
NOC_UNREACHABLE_SENTINEL: int = 0xFFFFFFFF

# Grid dimensions (cols x rows) per architecture. Raw SOC grid including
# non-Tensix rows/cols (ARC, DRAM, ETH, routers).
GRID_SIZES: dict[str, tuple[int, int]] = {
    "BLACKHOLE": (17, 12),
    "WORMHOLE": (10, 12),
}

# Tensix-only grid dimensions (cols x rows). These are what the viewer
# actually renders -- non-Tensix rows/cols are dropped entirely so the
# rendered grid matches the physical Tensix compute-core layout.
#   Blackhole: cols 1-7, 10-16 (14) × rows 2-11 (10) = 140 cores.
#   Wormhole : cols 1-4, 6-9 (8) × rows 1-5, 7-11 (10) = 80 cores.
TENSIX_GRID_SIZES: dict[str, tuple[int, int]] = {
    "BLACKHOLE": (14, 10),
    "WORMHOLE": (8, 10),
}

# Nominal max AICLK (MHz) used to synthesize a chip-level utilization for
# full-mode cell coloring when no per-core metric is available.
AICLK_NOMINAL_MAX_MHZ: dict[str, float] = {
    "BLACKHOLE": 1400.0,
    "WORMHOLE": 1000.0,
}

# Per-chip power budget (W) for full-mode utilization synthesis.
# Hardcoded from Tenstorrent published specs rather than pyluwen's
# `board_power_limit` (which is ambiguous on multi-chip cards: same 550 W is
# reported on every chip of a p300, so it can't be taken as either per-chip
# or per-card without ambiguity).
#   Blackhole: 300 W per chip (p150a card TDP; p300 = 2 of these).
#   Wormhole : 160 W per chip (n150 TDP; n300 = 2 of these).
CHIP_POWER_BUDGET_W: dict[str, float] = {
    "BLACKHOLE": 300.0,
    "WORMHOLE": 160.0,
}

# Non-Tensix cell coordinates (NOC0) for Blackhole, read from
# tt-metal/tt_metal/soc_descriptors/blackhole_140_arch.yaml.
#   arc:  [ 8-0 ]
#   pcie: [ 2-0, 11-0 ]
#   dram: every cell in cols 0 and 9 (across all 12 rows)
# Anything else in rows 0-1 (or at col 8 outside arc) is a plain NoC router.
BLACKHOLE_ARC_COORDS: set[tuple[int, int]] = {(8, 0)}
BLACKHOLE_PCIE_COORDS: set[tuple[int, int]] = {(2, 0), (11, 0)}
BLACKHOLE_DRAM_COLS: set[int] = {0, 9}

# Wormhole infra layout (coarse; exact coords live in
# tt-metal/tt_metal/soc_descriptors/wormhole_b0_80_arch.yaml).
WORMHOLE_ETH_ROWS: set[int] = {0, 6}
WORMHOLE_DRAM_COLS: set[int] = {0}

# Chip counts for each supported topology.
# DUAL_P300: 2 x p300 cards, each hosting 2 Blackhole chips = 4 chips total.
CHIP_COUNT_BY_TOPOLOGY: dict[str, int] = {
    "SINGLE_P150A": 1,
    "DUAL_P300": 4,
    "OCTO_P150A": 8,
}

# Board-type strings (lowercased) from tt_umd.TTDevice.get_board_type() -> normalized family.
BOARD_TYPE_MAP: dict[str, str] = {
    "p150a": "p150a",
    "p150b": "p150a",
    "p150c": "p150a",
    "p300a": "p300",
    "p300b": "p300",
    "p300c": "p300",
}

# Architectures whose debug register base we know matches RISCV_DEBUG_REGS_BASE.
SUPPORTED_DEBUG_REG_ARCHES: set[str] = {"BLACKHOLE", "WORMHOLE"}

# UI banner for live mode.
LIVE_MODE_BANNER: str = "INVASIVE SAMPLING ACTIVE"

# Color thresholds (overall utilization percent -> color name).
COLOR_THRESHOLD_LOW: float = 0.30    # < 30% : green
COLOR_THRESHOLD_HIGH: float = 0.70   # > 70% : red
# Between thresholds: yellow.

# Live-mode scan cost per core in microseconds (5 NOC ops * ~3us each).
LIVE_PER_CORE_SCAN_US: int = 15

# Default refresh rate (seconds per tick).
DEFAULT_REFRESH_RATE_S: float = 1.0

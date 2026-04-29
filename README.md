# tt-core-viewer

Live per-core **Tensix utilization viewer** for Tenstorrent NPUs. A btop-style
TUI that renders every chip's Tensix grid as a color-coded heatmap, with
board-level telemetry (power, temperature, clock, DRAM, IO) in the header and
topology-aware tiled layout for single- or multi-card systems.

```
╭─ P300-A · Chip 0 · 0000:01:00.0 ────────── 55% util ─╮
│  CLK    800 MHz                                      │
│  TEMP     49 °C                                      │
│  PWR  165/300 W           ASIC 31/125 W · 740 mV     │
│  UTIL      55 %           120/140 active             │
│  DRAM 8/8 banks           52°C · 0 errs              │
│  IO        PCIe           link up                    │
│   00 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 │
│ 0 DR ┼┼ PC ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ AR DR ┼┼ PC ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ │
│ 1 DR ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ DR ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ ┼┼ │
│ 2 DR ██ ██ ██ ██ ██ ██ ╳╳ ┼┼ DR ██ ╳╳ ██ ██ ██ ██ ██ │
│ 3 DR ██ ██ ██ ██ ██ ██ ╳╳ ┼┼ DR ██ ╳╳ ██ ██ ██ ██ ██ │
│ ...                                                   │
╰──────────────────────────────────────────────────────╯
```

Cell legend:
- `██` active Tensix core, colored by utilization (smooth gradient dark-green → lime → amber → red)
- `╳╳` harvested core
- `┼┼` NoC router (no compute / no memory)
- `AR` ARC MCU · `PC` PCIe controller · `DR` DRAM bank

## Supported hardware

- **Blackhole** — p150a single-chip, 2× p300 (= 4 chips), 8× p150a
- **Wormhole_B0** — n150, n300 (MVP support)

Detection uses [pyluwen](https://github.com/tenstorrent/pyluwen) as the primary
path; tt-umd is an optional fallback (and crashes on firmware ≥ 19.6, so
pyluwen is preferred in practice).

## Requirements

- Python 3.10+
- `pyluwen ~= 0.8.0` (required)
- `tt-umd == 0.9.4` (optional `[hardware]` extra)
- A Tenstorrent card with kernel driver loaded (`/dev/tenstorrent/*` present)

## Install

```bash
git clone https://github.com/changh95/tt-top.git
cd tt-top
pip install -e .
```

With the optional tt-umd fallback:

```bash
pip install -e '.[hardware]'
```

## Run

Basic — full-mode grid at 1 Hz on Blackhole:

```bash
tt-core-viewer --arch blackhole --refresh-rate 1.0 --mode full
```

All three modes:

```bash
tt-core-viewer --arch blackhole --refresh-rate 0.5 --mode live      # non-invasive real-time telemetry (default daily-use)
tt-core-viewer --arch blackhole --refresh-rate 1.0 --mode profiler  # ttnn post-run per-core data
tt-core-viewer --arch blackhole --refresh-rate 0.5 --mode full      # invasive per-core FPU/SFPU sampling (opt-in)
```

## CLI reference

| flag             | required | values                              | default       |
|------------------|----------|--------------------------------------|---------------|
| `--mode`         | **yes**  | `full`, `profiler`, `live`           | —             |
| `--arch`         | no       | `blackhole`, `wormhole`              | auto-detect   |
| `--refresh-rate` | no       | float > 0 (seconds)                  | `1.0`         |
| `--layout`       | no       | `tile`                               | `tile`        |
| `--log-level`    | no       | `debug`, `info`, `warn`, `error`     | `info`        |
| `--version`      | flag     | —                                    | —             |

## Keybindings (in-TUI)

| key | action |
|-----|--------|
| `q` | quit |
| `p` | pause / resume |
| `c` | cycle size mode (REGULAR → COMPACT → MICRO) |
| `m` | mode switch placeholder (restart required) |
| `?` | help overlay |

## Terminal size

btop-style render gate. Minimum sizes per topology:

- **SINGLE_P150A (Blackhole)**: ~60 × 25
- **DUAL_P300 (4 chips, Blackhole)**: **~215 × 25** for REGULAR mode
- **OCTO_P150A (8 chips)**: auto-stacks to 2 rows of 4 in MICRO mode

If the terminal is too small, the gate shows required/current dims and a
specific shortfall; resize and the grid auto-renders.

## Telemetry modes

- **`live`** — non-invasive real-time telemetry. Reads
  `pyluwen.PciChip.get_telemetry()` (board-level: CLK, TEMP, PWR, DRAM, IO).
  Per-cell color is synthesized from `input_power / CHIP_POWER_BUDGET_W`
  (300 W Blackhole, 160 W Wormhole per chip), so all active Tensix cells on
  a chip share the chip-level value. Safe to leave running; this is the
  daily-use mode.

- **`profiler`** — lazy `import ttnn`, reads
  `ttnn.get_latest_programs_perf_data()`. Non-invasive but post-run (shows
  the most recently completed program).

- **`full`** — invasive per-core sampling. Writes to `PERF_CNT_FPU1/FPU2`
  registers via `noc_write32` and reads the counters. Gives real per-core
  FPU/SFPU utilization but can perturb running kernels; strict safety
  policy refuses to sample cores that can't be proved idle. On pyluwen-only
  hosts (firmware ≥ 19.6) this currently shows `??` until a pyluwen-native
  reset-state read path is wired safely (see [TODO.md §1](TODO.md)).

## Troubleshooting

**All Tensix cells show `??` in full mode.** Expected on pyluwen-only hosts —
strict safety policy refuses to sample without a reset-state check. Tracked
as [TODO §1](TODO.md).

**`tt_umd.TTDevice.create()` segfaults or `Cluster()` throws on ETH
heartbeat.** Firmware vs tt-umd-version mismatch (seen on firmware 19.6
against tt-umd 0.9.4 tested against 19.5). tt-core-viewer detects and falls
back to pyluwen automatically.

**Segfault when running `--version` on a box with cards.** The topology
probe is opt-in via `TT_VIEWER_PROBE_ON_VERSION=1`. Default `--version`
just prints the version.

**Telemetry shows `—` everywhere.** A prior run may have parked the chip
in low power. Current builds no longer call `set_power_state(False)` on
shutdown and defensively wake chips on startup — restart tt-core-viewer.

## Development

```bash
pip install -e '.[dev]'
pytest               # 122+ tests, all hardware mocked
ruff check           # lint
```

`tests/conftest.py` mocks `pyluwen`, `tt_umd`, `SocDescriptor`, and
`TTDevice` so CI can run without cards.

## Project structure

```
tt_core_viewer/
  cli.py              CLI argparse + entry point
  detect.py           topology detection (pyluwen-first)
  model.py            dataclasses (Chip, ChipSet, Grid, Cell, CellStatus, ...)
  app.py              Textual App: top bar / panels / bottom bar
  logging_setup.py    stdlib logging to stderr
  constants.py        grid sizes, register offsets, power budgets, NOC-tile maps
  telemetry/
    base.py           TelemetrySource ABC + ring-buffer history
    full.py           board telemetry + synthesized per-cell util
    profiler.py       ttnn.get_latest_programs_perf_data()
    live.py           invasive HW perf counters with safety guard
  layout/
    grid.py           render_chip_panel, CoreGridWidget, MultiChipGrid
    render_gate.py    btop gate + SizeMode selection
    color.py          7-step gradient + RGB interpolation, chrome tokens
    sparkline.py      ring-buffer Sparkline helper
```

## More

- Design spec: [tt-core-viewer-design.md](tt-core-viewer-design.md)
- Mockup: [tt-core-viewer-mockup.html](tt-core-viewer-mockup.html)
- Open items: [TODO.md](TODO.md)

## License

TBD.

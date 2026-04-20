# tt-core-viewer — TODO

Work still to do, ranked high → low. Each item lists the rough effort estimate and the file(s) most affected.

---

## High priority

### 1. Pyluwen-native live mode (per-core FPU/SFPU/RISC-V)
**Effort:** medium (30–60 min). **Files:** `telemetry/live.py`, `constants.py`.
Current `LiveTelemetrySource` refuses to sample when the device handle lacks `get_risc_reset_state` (strict safety policy). Pyluwen handles don't expose that method, so live mode currently marks every Tensix cell `BUSY_SKIPPED` on pyluwen hosts — exactly what the user is hitting.
- Read the RISC-V reset register directly via `noc_read32(core_x, core_y, RISCV_DEBUG_REGS_BASE + RESET_OFFSET)`.
- Decode the bitmask (all 5 RISCs must be in reset → safe to sample).
- Hook a pyluwen-native `_is_in_reset(core)` helper; the rest of the sampling flow already works.
- Requires confirming the reset register offset from `tt-metal/tt_metal/hw/inc/blackhole/tensix.h`.

### 2. Per-bank DRAM coloring
**Effort:** small (15–20 min). **Files:** `telemetry/full.py`, `layout/grid.py`.
Pyluwen exposes `gddr01_temp`, `gddr23_temp`, `gddr45_temp`, `gddr67_temp` (4 fields, 2 banks each). Map these to DRAM cells in cols 0 and 9 so different banks render in different heat colors. Currently all `DR` cells use `max_gddr_temp` → all identical color.

### 3. `--unsafe-live` escape hatch
**Effort:** tiny (5 min). **Files:** `cli.py`, `telemetry/live.py`.
Plumb `safety_policy="best_effort"` through the CLI. Lets users run pyluwen-live without the reset-state check when they know no kernel is running (e.g. during tt-burnin, which doesn't use perf counters). Useful before item 1 lands.

---

## Medium priority

### 4. Throttle warning
**Effort:** small. **Files:** `layout/grid.py`, `layout/color.py`.
When `power / power_budget > 0.90` or `temp > 85°C`, flash UTIL row red or add a ⚠ indicator. Currently a throttling chip looks identical to a healthy one.

### 5. Minimal sparklines on TEMP + PWR
**Effort:** small-medium. **Files:** `layout/grid.py`.
Ring buffers in `TelemetrySource` are already collecting 12 samples per metric, nothing renders them anymore. Re-add tiny sparklines (just TEMP and PWR, not everything) so thermal and power trends are readable. Keep them short and low-contrast so they don't flash on every refresh.

### 6. Top bar multi-chip aggregates
**Effort:** small. **Files:** `app.py`.
On DUAL_P300 (4 chips), the top bar should show max-temp and total-power across chips so you can spot the hottest chip without reading every panel.

### 7. Runtime mode switch (`m` keybinding)
**Effort:** medium. **Files:** `app.py`, `telemetry/*`.
Currently `m` is a placeholder that flashes "restart required". Real hot-swap between `full ↔ profiler` would let users A/B compare without exiting. `live` stays start-only because the safety-gate + banner logic expects that.

### 8. SRAM live-%
**Effort:** uncertain — requires investigation. **Files:** new wrapper.
Currently dropped from V1 because no public API exposes per-core L1 occupancy. If tt-metal adds an allocator-query API in a future release, surface it.

---

## Low priority / polish

### 9. Harvested detection via tt_umd (when available)
`detect.py` reads `tensix_enabled_col` from pyluwen telemetry today. `SocDescriptor.get_harvested_cores()` is more authoritative when tt_umd is healthy. Wire as a preferred path with pyluwen as fallback.

### 10. Live-mode TOCTOU window
`get_risc_reset_state()` → `noc_write32()` has a microseconds-wide race. Either document (README + in-app `?` help) or batch sample (start-all → sleep → stop-all → read-all) to shrink the window.

### 11. `--sample-stride N`
For live mode at high refresh rates on 8-chip systems, sample every Nth core to shrink scan time. Currently the feasibility gate just warns; offering a tradeoff is better UX.

### 12. Profiler mode per-core parsing
`ttnn.get_latest_programs_perf_data()` returns chip-level. For real per-core, parse the profiler trace files. Non-trivial — defer until real user demand.

### 13. Auto-arch detection
Make `--arch` optional. Derive from `pyluwen_chip.as_bh()` / `as_wh()`. Eliminates one flag on single-arch systems.

### 14. Focus sidebar (design doc §4.4)
Post-MVP per the mockup. Arrow-key-navigable per-core detail pane with 30s sparkline and 3×3 neighbor average. Requires live mode to be genuinely useful.

### 15. Idle-floor visibility
Cells at 0–5% render `██` in `#1f6b3a` dark green — barely visible on dark chrome. Consider a visibility floor (min color lightness) or a dim-block glyph at exact 0%.

### 16. Flash monitoring
User reported occasional flashing even after the fingerprint-quantization fix. If it returns, coarsen bucketing further or add a dirty-flag path that bypasses `update_chip` entirely when no fingerprint-visible value changed.

---

## Docs / housekeeping

### 17. README
Top-level README is a stub. Write a user-facing quickstart: install, `--mode` options, troubleshooting (firmware vs tt_umd mismatch, `TT_VIEWER_PROBE_ON_VERSION`, `CHIP_POWER_BUDGET_W` per-arch).

### 18. CI-runnable tests
All 122 tests pass locally without hardware (HW libs mocked in `conftest.py`). Add a GitHub Actions workflow running `pytest && ruff check` on every PR.

### 19. `pyproject.toml` polish
- Confirm `pyluwen~=0.8.0` is the right pin for the range of firmware versions we want to support.
- Add `[project.scripts] tt-core-viewer = "tt_core_viewer.cli:main"` if not already there so the installed binary works.
- Classifiers, URLs, author metadata.

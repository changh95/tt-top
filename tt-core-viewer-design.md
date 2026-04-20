# tt-core-viewer — CLI frontend design

Companion spec for `tt-core-viewer-mockup.html`. Covers design principles, layout system, color tokens, component specs, and Textual/Rich implementation notes.

---

## 1. Design principles

Four principles, in priority order. When they conflict, earlier wins.

**P1 · Grid legibility first.** Everything else is chrome. The moment the cell grid becomes hard to read — blown up too large, crammed too small, visually fighting the chrome — we've failed. Cells get the largest budget; chrome gets what's left.

**P2 · Surface the safety invariant.** Live-mode's strict "no write without reset verification" is a defining feature. The UI must name it, not hide it — magenta `BUSY_SKIPPED` cells are *intentional*, not a bug. The legend and status bar teach users *why*.

**P3 · Graceful degradation, never a hard fail.** If the terminal is too small, the gate is actionable (shows shortfall, offers paths). If the topology is extreme (8×p150a), cells compress 2-char → 1-char before panels disappear. If a telemetry source is unavailable, show `—` not a traceback.

**P4 · Minimal chrome, maximum signal.** Claude-code's restraint on status-bar clutter; btop's generosity with sparklines and color bars. Every glyph should encode state.

---

## 2. Layout system

### 2.1 Canvas

Textual runs in the whole terminal viewport. The viewport is divided into **three horizontal bands**:

```
┌──────────────────────────────────────────┐
│ top bar (2 rows, fixed)                  │
├──────────────────────────────────────────┤
│                                          │
│ main region (chip panels, flex)          │
│                                          │
├──────────────────────────────────────────┤
│ bottom bar (3 rows, fixed)               │
└──────────────────────────────────────────┘
```

- **Top bar** — 2 rows: border + content. Identity, topology, mode, refresh rate, fps, health dot.
- **Main region** — flex. Holds a `Horizontal` of per-chip `CoreGridWidget`s. In focus mode, a right-docked `FocusSidebar` is added.
- **Bottom bar** — 3 rows: border + content + border. Stats, legend, keybindings.

### 2.2 Per-chip panel

Each chip is one rounded-corner panel (`╭╮╰╯`) at ~50 cols × ~22 rows in the DUAL_P300 view. Internal structure:

```
╭─ P300-A · Chip 0 · 0000:01:00.0 ─────── 62% util ─╮
│                                                    │
│  CLK    1000 MHz   ▇▇▇▆▅▄▃   stable               │  ← telemetry strip (4 rows)
│  TEMP     46 °C    ▁▂▃▂▁▂▃   cool                 │
│  PWR    34.2 W     ▂▃▄▅▄▃▂   740 mV · 46.2 A     │
│  UTIL      62 %    ████████░░░░   135/137 active  │
│                                                    │
│       1  2  3  4  5  6  7    10 11 12 13 14 15 16 │  ← column ruler
│    2  ██ ██ ██ ██ ██ ▓▓ ░░   ██ ██ ██ ██ ██ ██ ██ │
│    3  ██ ██ ▓▓ ░░ ▓▓ ██ ██   ██ ██ ██ ▓▓ ██ ██ ██ │  ← grid + row ruler
│   ...                                              │
│   11  ██ ██ ██ ██ ██ ██ ██   ██ ██ ██ ██ ██ ██ ██ │
│                                                    │
╰────────────────────────────────────────────────────╯
```

The **3-column gap** between `7` and `10` mirrors Blackhole's non-Tensix NoC band, so the visual shape of the grid communicates the chip's physical layout.

### 2.3 Sizing budget (DUAL_P300)

| region          | cols | rows |
| --------------- | ---- | ---- |
| per-chip panel  | 50   | 22   |
| inter-chip gap  | 1    | —    |
| 4 chips tiled   | 203  | 22   |
| top bar         | full | 2    |
| bottom bar      | full | 3    |
| **total min**   | 210  | 32   |

This matches the `~210 cols` empirical threshold verified on hardware. Update `PER_CHIP_CHROME_COLS` to **4** (panel borders `│ … │`) and `INTER_CHIP_GAP_COLS` to **1** — currently set to 6 and 3 respectively, which overshoot by ~25 cols (known limitation #7 in `CLAUDE.md`).

---

## 3. Component specs

### 3.1 Top bar

```
╭──────────────────────────────────────────────────────────────────────╮
│ tt-core-viewer 1.0   BLACKHOLE · DUAL_P300 · 4 chips   full @ 10 Hz  │
│                tick 98 ms · scan 1.1 ms · 10.2 fps    ● healthy      │
╰──────────────────────────────────────────────────────────────────────╯
```

**Tokens**: app name → `accent` (blue); topology → `fg-soft`; mode → `accent-strong`; rates → `muted`; health dot → `ok` (green) / `warn` (yellow) / `err` (red).

**Live fields**: mode, refresh rate, tick ms, scan ms, fps, health. `tick` is end-to-end sample-to-paint; `scan` is telemetry-call-only. Diverging values reveal whether lag is sampling or rendering.

### 3.2 Telemetry strip (per chip)

Replaces the current dense single line. **Four rows**, one per metric family:

```
CLK    1000 MHz   ▇▇▇▆▅▄▃   stable
TEMP     46 °C    ▁▂▃▂▁▂▃   cool
PWR    34.2 W     ▂▃▄▅▄▃▂   740 mV · 46.2 A
UTIL      62 %    ████████░░░░   135/137 active
```

Each row: **label (4ch) · value (right-aligned, 9ch) · sparkline (last ~12 samples, 7ch) · context (free-form)**. Sparklines use `▁▂▃▄▅▆▇█` colored by metric family (cool/warm/hot).

**Rationale**: Four rows trade vertical space (4 rows per chip) for scan-ability. A user checking thermal health across 4 chips doesn't have to read left-to-right through each line — they read the TEMP row down the page. Also, sparklines encode trend ("is this stable or climbing?") which the single-line version loses entirely.

**Fallback**: if vertical space is tight (8-chip compact mode), the strip collapses to one line: `62% · 46°C · 34W`.

### 3.3 Cell grid

**Cell**: 2-char unicode full block `██` styled with foreground color. At 1-char mode, `█`.

**Color gradient (7 steps)**:

| bucket | range  | token            | feel          |
| ------ | ------ | ---------------- | ------------- |
| 0      | 0–10   | `c-0` dark green | cold / idle   |
| 1      | 10–25  | `c-1` green      | low           |
| 2      | 25–40  | `c-2` bright grn | moderate-low  |
| 3      | 40–55  | `c-3` lime       | moderate      |
| 4      | 55–70  | `c-4` amber      | warm          |
| 5      | 70–85  | `c-5` orange     | hot           |
| 6      | 85–100 | `c-6` red        | saturated     |

Seven steps (not three) because a 3-color palette collapses too much signal — a chip running at 85% looks identical to one at 100%. Seven is btop's default and matches human discriminability.

**Special states** (override gradient):

| state          | token      | render           |
| -------------- | ---------- | ---------------- |
| `BUSY_SKIPPED` | `c-busy`   | magenta `██`     |
| `HARVESTED`    | `c-harv`   | grey `██` with strikethrough |
| `NON_TENSIX`   | (omitted)  | rendered as gap — NOT a grey cell |

`NON_TENSIX` must be a *gap*, not a grey cell — it mirrors the physical NoC layout and keeps the Tensix topology legible.

### 3.4 Column / row rulers

Column numbers above the grid, row numbers to the left. Dim `fg-dim` so they don't compete with cells. In compact mode (1-char cells), hide row labels on odd rows; at extreme compression, hide rulers entirely.

### 3.5 Bottom bar

Two content rows inside a rounded border:

```
╭───────────────────────────────────────────────────────────────────────────────╮
│ ACTIVE 548 (97.9%)   SKIPPED 0   HARVESTED 9    legend: ▌▌▌▌▌▌▌ idle→hot      │
│ ▌ skipped  ▌ harvested              [q] quit [p] pause [m] mode [?] help      │
╰───────────────────────────────────────────────────────────────────────────────╯
```

**Left half**: live counts. **Right half**: keybindings, right-aligned. The legend lives here (not floating) so it's always visible and doesn't steal grid space.

---

## 4. Screens

### 4.1 Main view (DUAL_P300, full mode, 10 Hz)

Four tiled panels, left-to-right by chip index. Panel titles include board (`P300-A`/`P300-B`), chip index, and BDF so a user debugging can correlate to `lspci`. Util % surfaces on the title bar's right edge.

### 4.2 Too-small gate (btop-style)

Instead of a stoic "too small," the gate is a centered rounded box that shows:

- Current topology
- Required dims (e.g. `210 × 32`)
- Current dims (each dimension colored independently — red if insufficient, green if OK)
- Shortfall (e.g. `short by 90 cols · 4 rows`)
- Actionable next steps: resize, zoom out, tmux, switch to 1-char cells

A pulsing `⠋` spinner below "waiting for resize" signals the app is still live and will auto-render the moment the terminal is large enough.

**Copy principles** (from `design:ux-copy`):

- State the problem in plain English, not in jargon (`terminal too small` > `render dimensions exceed viewport`)
- Show *both* the requirement and the current state, not just one
- Lead with the fastest fix (resize), then fallbacks
- Never blame the user

### 4.3 Live mode (with full legend)

A single chip at zoom 1, with a **legend column to the right of the grid**. This teaches `BUSY_SKIPPED` in context. The footer mentions **Principle 1** explicitly:

> `Principle 1: no noc_write32 on a core we can't verify in reset`

and offers `u` (unsafe) as a V2 keybinding that's currently inert but reserves the affordance.

### 4.4 Cell-focus sidebar (V2)

Pressing `Space` pins a 38-col right-docked sidebar. Shows:

- Chip + core coords
- Status
- Current metric name (e.g. `FPU_OR_SFPU_INSTRN`) + value + bar
- Time since last state transition
- 30-second sparkline
- 3×3 neighbor average (helps spot row/col-localized patterns)
- Chip-wide average for comparison
- Keybinding reminders scoped to focus mode

The focused cell gets a chevron `► ` prefix on its row label (simpler than an overlay box, avoids fighting Textual's reactive update model). Arrow keys move the focus; `Esc` exits focus mode.

### 4.5 8×p150a compact mode

The extreme-chip-count case. Changes vs main view:

- Cells: `1-char` blocks
- Telemetry strip: collapses to one line (`62% · 46°C · 34W`)
- Row labels: shown only on even rows
- Chip groups: arranged as **2 rows of 4** when width < single-row threshold; separated by a dotted divider
- A hint in the top bar suggests `tmux` or cell-size cycling with `c`

---

## 5. Color tokens

From `tt_core_viewer/layout/color.py` — proposed additions in **bold**.

```python
# Current V1 palette
IDLE      = "green"            # <30
WARM      = "yellow"           # 30–70
HOT       = "red"              # >70
BUSY      = "magenta"          # BUSY_SKIPPED
HARVESTED = "dim strike grey"  # HARVESTED

# Proposed V2 palette (7-step gradient + semantic tokens)
GRADIENT = [
    "#1f6b3a",  # c-0 dark green   0–10
    "#2a8a4a",  # c-1              10–25
    "#3fb950",  # c-2 green        25–40
    "#9bc74a",  # c-3 lime         40–55
    "#d29922",  # c-4 amber        55–70
    "#f0883e",  # c-5 orange       70–85
    "#f85149",  # c-6 red          85–100
]
BUSY_SKIPPED = "#c558c5"  # magenta
HARVESTED    = "#3b3f46"  # grey, + strikethrough
NON_TENSIX   = None       # render as gap

# Chrome tokens (for Textual CSS)
BG          = "#0a0d12"
PANEL       = "#11161d"
CHROME      = "#2a323d"
CHROME_HI   = "#3b4656"
FG          = "#e6edf3"
FG_SOFT     = "#b8c2cd"
FG_MUTED    = "#7d8590"
FG_DIM      = "#4d5661"
ACCENT      = "#58a6ff"
ACCENT_HI   = "#79b8ff"
OK          = "#3fb950"
WARN        = "#d29922"
ERR         = "#f85149"
```

All cell colors must remain distinguishable at common terminal color profiles (`xterm-256color`, truecolor). Rich's auto-downgrade handles most cases; verify with `TERM=xterm-256color TTY_DUMP=1 python -m tt_core_viewer ...`.

---

## 6. Accessibility notes

(Brief — full WCAG pass is a follow-up if requested.)

- **Color is never the only signal.** `HARVESTED` also gets strikethrough. `BUSY_SKIPPED` is magenta — a hue intentionally distinct from the red→green axis, so it survives red-green colorblindness. Consider adding a pattern fill (e.g. `▚` instead of `██`) for `BUSY_SKIPPED` as a V2 toggle.
- **Keyboard only.** No mouse interactions are required. All keybindings appear in the bottom bar.
- **Motion.** Sparklines update 1/s by default, not every tick. Reduces flicker and respects "reduced motion" expectations.
- **Screen readers.** Textual's a11y story is limited; surface the chip/cell state in a `--dump-state` machine-readable output for tooling consumers.

---

## 7. Implementation notes

### 7.1 Textual wiring

- Top bar: `Static` widget with `markup=True`, re-rendered on each tick with interpolated values.
- Chip panels: `CoreGridWidget` already sets `styles.width/height/margin` explicitly (ADR-001 point 4). Add a nested `VerticalGroup` for the header → telemetry strip → grid.
- Telemetry strip: one `Static` per metric row, updated independently so sparklines don't jank the grid.
- Sidebar: `Vertical` widget dock-right, conditionally mounted when focus state is truthy. Unmounts on `Esc`.
- Gate: full-screen `Static` with ASCII box; replaces chip panel mount when `RenderGate.allow == False`.

### 7.2 Compact mode toggle

Add `SizeMode` enum in `model.py`:

```python
class SizeMode(str, Enum):
    REGULAR = "regular"   # 2-char cells, 4-line header
    COMPACT = "compact"   # 1-char cells, 1-line header
    MICRO   = "micro"     # 1-char, no rulers — 8×p150a fallback
```

`layout/render_gate.py` picks the largest mode that fits; user can force smaller with `c`.

### 7.3 Sparkline ring buffer

Each metric needs a small ring buffer — 12 samples for the telemetry strip, 30 samples (or 30s worth at current refresh) for the focus sidebar. Keep in `TelemetrySource`; don't store in widget state so mode-switches don't wipe history.

### 7.4 Rollout order

1. Swap color palette → 7-step gradient (cheap, high impact).
2. Telemetry strip → 4 rows + sparklines (medium, highest design target priority).
3. Tune `PER_CHIP_CHROME_COLS=4`, `INTER_CHIP_GAP_COLS=1` → unblock DUAL_P300 at narrower widths.
4. Gate rewrite with actionable copy.
5. Compact mode (for 8×p150a) — requires touching both `render_gate.py` and `grid.py`.
6. V2: focus sidebar.

Steps 1–4 are pure UI and don't touch the `pyluwen`/`tt_umd` paths or the safety invariant.

---

## 8. Design targets — coverage

| target (from CLAUDE.md)                    | addressed in                                  |
| ------------------------------------------ | --------------------------------------------- |
| Multi-chip tiled layout at extreme counts  | §4.5 (8×p150a compact mode, 2-row grouping)   |
| btop-style gate message                    | §4.2 (actionable gate with shortfall + fixes) |
| Per-chip telemetry header strip            | §3.2 (4-row strip with sparklines)            |
| Cell-focus / selected-core sidebar         | §4.4 (V2 preview, 38-col docked sidebar)      |

---

## 9. What's intentionally out of scope

- **Mouse support.** Terminals with mouse can scroll / click, but the design assumes keyboard-only parity. Future work.
- **Truecolor detection.** Assume Rich handles color downgrade. Verify once, document, move on.
- **Theming.** One dark theme. Light theme deferred — the product's primary users run in dark terminals, and the semantic colors (red/amber/green) stay readable on light with palette swap, not a rework.
- **Animation beyond sparklines.** Smooth transitions between sample frames would require interpolation state in widgets; not worth the complexity at 10 Hz.

---

**See also:**

- `tt-core-viewer-mockup.html` — rendered preview of all five screens
- `CLAUDE.md` — project context, ADR-001, known limitations
- `.omc/specs/deep-interview-tt-core-viewer.md` — original spec
- `.omc/plans/tt-core-viewer-consensus-plan.md` — approved plan

# Physical Design Engineer Onboarding Guide — DEF/LEF Viewer

Welcome to the `def-lef-viewer` guide for physical design (PD) engineers starting a new block or chip-level design. This document covers how to export clean DEF/LEF checkpoints from OpenROAD, Cadence Innovus, and Synopsys ICC2, how to run the viewer across Desktop, Web, and Headless CI workflows, how to interpret every automated QA issue code, and practical tips for advanced-node designs.

---

## 1. Producing DEF/LEF Checkpoints in PnR Flows

Every PnR tool tracks design state across key milestones: **floorplan**, **place**, **CTS (clock tree synthesis)**, and **route**. Always pass your **tech LEF**, **standard-cell LEF**, and **all hard-macro LEFs** together so the viewer resolves macro sizes, pins, orientations, and obstructions accurately.

Ready-to-use Tcl hooks live in [`eda_integrations/`](../eda_integrations/):

| Tool | Hook Script | DEF Export Command | Optional Abstract LEF |
| :--- | :--- | :--- | :--- |
| **OpenROAD** | `eda_integrations/openroad_hook.tcl` | `write_def` | `write_abstract_lef` |
| **Cadence Innovus** | `eda_integrations/innovus_hook.tcl` | `defOut` | `write_lef_abstract` |
| **Synopsys ICC2** | `eda_integrations/icc2_hook.tcl` | `write_def` | `write_lef` |

### 1.1 Recommended Checkpoint Contents

| Checkpoint | What to Dump / Verify | Typical Flags |
| :--- | :--- | :--- |
| **floorplan** | Die boundary (`DIEAREA`), rows, macro placement (`FIXED`/`PLACED`), halos, placement/routing blockages, I/O pins, power grid (`SPECIALNETS`) | Default PNG export; `--show-obs` to check macro blockages |
| **place** | Standard-cell placement, legality, macro channel congestion, critical net topology | `--show-obs --flightlines` |
| **cts** | Clock buffers, post-CTS macro/stdcell clearances, updated halos & blockages | `--check --strict` |
| **route** | Final routing checkpoints, pin access, zero overlaps/out-of-die violations before signoff | `--check --strict --dpi 300` |

### 1.2 OpenROAD

```tcl
source eda_integrations/openroad_hook.tcl

set ::env(DLV_TECH_LEF)   "pdk/tech.lef"
set ::env(DLV_LEF_FILES)  "pdk/stdcell.lef"
set ::env(DLV_MACRO_LEFS) "macros/sram_1rw.lef macros/pll.lef"
set ::env(DLV_OUT_DIR)    "reports/dlv"

dlv_openroad_checkpoint "floorplan"
dlv_openroad_checkpoint "place" -flightlines 1
dlv_openroad_checkpoint "cts"   -strict 1
dlv_openroad_checkpoint "route" -strict 1 -dpi 300
```

### 1.3 Cadence Innovus

```tcl
source eda_integrations/innovus_hook.tcl

set ::env(DLV_TECH_LEF)   "pdk/tech.lef"
set ::env(DLV_LEF_FILES)  "pdk/stdcell.lef"
set ::env(DLV_MACRO_LEFS) "macros/sram_1rw.lef macros/pll.lef"

dlv_innovus_checkpoint "floorplan" -def_options "-floorplan -netlist" -show_obs 1
dlv_innovus_checkpoint "place"     -def_options "-floorplan -netlist -routing"
dlv_innovus_checkpoint "cts"       -strict 1
dlv_innovus_checkpoint "route"     -strict 1 -write_lef 1
```

### 1.4 Synopsys ICC2

```tcl
source eda_integrations/icc2_hook.tcl

set ::env(DLV_TECH_LEF)   "pdk/tech.lef"
set ::env(DLV_LEF_FILES)  "pdk/stdcell.lef"
set ::env(DLV_MACRO_LEFS) "macros/sram_1rw.lef macros/pll.lef"

dlv_icc2_checkpoint "floorplan" -def_include {rows tracks blockages bounds specialnets}
dlv_icc2_checkpoint "place"     -show_obs 1 -flightlines 1
dlv_icc2_checkpoint "clock"     -strict 1
dlv_icc2_checkpoint "route"     -strict 1 -write_lef 1
```

> **Tip:** Set `DLV_FAIL_ON_QA=0` during early exploratory floorplanning if you want checkpoints dumped and rendered without aborting the Tcl run on QA violations.

---

## 2. Usage Modes: Desktop vs. Web vs. Headless CI

All modes share the same `def-lef-viewer` CLI entrypoint (defined in `def_lef_viewer/cli.py`). You can also invoke it as `python -m def_lef_viewer`.

### 2.1 Desktop GUI Mode

Use for fast local inspection with interactive pan/zoom, layer toggles, and component inspection:

```bash
# Open empty GUI and browse for files interactively
def-lef-viewer

# Preload a DEF and multiple LEF files directly
def-lef-viewer --def checkpoints/floorplan.def --lef tech.lef stdcell.lef sram.lef
```

### 2.2 Browser-Based Web Mode

Use when working on a remote compute server or sharing the viewer with teammates without local GUI libraries:

```bash
# Start on localhost (default: 127.0.0.1:8765)
def-lef-viewer --web

# Bind to a specific interface and port
def-lef-viewer --web --host 0.0.0.0 --port 8765
```

Once running, open the printed URL in your browser and upload your `.def` and `.lef` files (or explore the built-in samples). The web server exposes:

- `GET /` — Interactive browser UI
- `GET /api/health` — Liveness probe (`{"status": "ok"}`)
- `GET /api/samples` — List built-in sample floorplans
- `GET /api/sample?name=<id>` — Load a sample floorplan JSON payload
- `POST /api/analyze` — Multipart upload (`def_file` + one or more `lef_files`) returning geometry, metrics, and QA issues

> **Note:** `--web` does not accept `--def`/`--lef` startup flags; upload files via the browser UI or `POST /api/analyze`.

### 2.3 Headless CI Mode

Headless mode is activated whenever any of `--export`, `--summary`, or `--check` is provided. Both `--def` and at least one `--lef` are **required**.

```bash
# Full CI check: render PNG + write JSON report + enforce QA gate
def-lef-viewer \
  --def checkpoints/floorplan.def \
  --lef tech.lef stdcell.lef sram.lef \
  --export reports/floorplan.png \
  --dpi 300 \
  --summary reports/floorplan.summary.json \
  --check

# Strict mode: fail CI on WARNINGs as well as ERRORs
def-lef-viewer \
  --def checkpoints/route.def \
  --lef tech.lef stdcell.lef sram.lef \
  --check --strict

# Stream JSON report directly to stdout (great for jq / pipelines)
def-lef-viewer \
  --def checkpoints/floorplan.def \
  --lef tech.lef stdcell.lef \
  --summary -

# Render macro OBS geometries and signal flightlines without text labels
def-lef-viewer \
  --def checkpoints/place.def \
  --lef tech.lef stdcell.lef sram.lef \
  --export reports/place.png \
  --dpi 200 --show-obs --flightlines --no-labels
```

### 2.4 CLI Exit Codes

| Exit Code | Meaning | Typical CI Action |
| :---: | :--- | :--- |
| `0` | Success (no `ERROR` issues with `--check`; no `WARNING` issues when `--strict` is set) | Pass job |
| `1` | `--check` failed (`error_count > 0`, or `--strict` with `warning_count > 0`) | Fail job & attach PNG/JSON artifacts |
| `2` | Missing/not-found DEF or LEF file, or invalid/incomplete CLI arguments | Fail job as configuration error |

### 2.5 Drop-In Makefile

Copy `eda_integrations/Makefile.template` into your design directory:

```bash
cp eda_integrations/Makefile.template Makefile.dlv
make -f Makefile.dlv ci DEF=checkpoints/floorplan.def LEFS="tech.lef stdcell.lef sram.lef"
make -f Makefile.dlv ci-all CKPT_DIR=checkpoints CHECKPOINTS="floorplan place cts route"
```

---

## 3. Interpreting QA Issue Codes & Severities

Automated checks in `def_lef_viewer/checks/floorplan.py` run in $O(N \log N)$ using sweep-line pruning and output structured findings both on stdout and inside the JSON report.

### 3.1 Exact Issue Codes

| Code | Severity | Meaning | How to Fix |
| :--- | :---: | :--- | :--- |
| `OVERLAP` | `ERROR` | Two placed components overlap geometrically. | Legalize placement or move overlapping macros/cells apart. |
| `OUT_OF_DIE` | `ERROR` | A placed component extends outside `DIEAREA` (checked against rectilinear polygon, tolerance `1.0` DBU). | Pull the macro/cell inside the die boundary (account for orientation/origin). |
| `PIN_OUT_OF_DIE` | `ERROR` | A placed I/O pin lies outside `DIEAREA` (tolerance `1.0` DBU). | Snap pin coordinates onto the die boundary edge. |
| `HALO_VIOLATION` | `ERROR` (hard) / `WARNING` (soft) | A component intrudes into another component's `HALO` (excludes direct body overlap, which is reported as `OVERLAP`). | Increase macro-to-macro or macro-to-cell spacing, or review soft halo rules. |
| `BLOCKAGE_VIOLATION` | `ERROR` (hard) / `WARNING` (soft) | A component overlaps a full `PLACEMENT` blockage. (Partial blockages are skipped for violation errors.) | Relocate cells/macros out of the blockage or verify blockage ownership. |
| `UNPLACED_COMP` | `WARNING` | A component is `UNPLACED` or missing placement coordinates. | Place the instance or verify intentional unplaced placeholders at early floorplan. |
| `UNPLACED_PIN` | `WARNING` | An I/O pin is `UNPLACED` or missing coordinates. | Run pin assignment / verify pin constraints. |
| `MISSING_LEF` | `WARNING` | No LEF `MACRO` definition found for a cell (grouped by cell name; viewer uses a `10 x 10 um` fallback). | Add the missing macro/stdcell LEF to `--lef`. |

### 3.2 Reading the JSON Report (`--summary`)

The JSON output contains three top-level keys:

- **`metrics`**: `design`, `units_dbu_per_um`, `die_area_um2`, `die_area_mm2`, `total_components`, `macro_count`, `stdcell_count`, `placed_count`, `fixed_count`, `unplaced_count`, `cover_count`, `macro_area_um2`, `macro_utilization_pct`, `stdcell_area_um2`, `stdcell_utilization_pct`, `total_pins`, `placed_pins`, `unplaced_pins`, `pins_by_direction`, `pins_by_side`, `pins_by_layer`, `row_count`, `blockage_count`, `region_count`, `net_count`, `specialnet_count`.
- **`summary`**: `total_issues`, `errors`, `warnings`.
- **`issues`**: List of objects with `code`, `severity`, `message`, `entities` (instance/pin names), and `rect_dbu` (`[x0, y0, x1, y1]` or `null`).

Example check with `jq`:

```bash
jq '.summary, (.issues[] | select(.severity=="ERROR"))' reports/floorplan.summary.json
```

---

## 4. Advanced-Node Practical Tips

When scaling up to FinFET/GAA nodes and multi-million-instance blocks, watch out for these common pitfalls:

1. **Multi-LEF Ordering & Missing Abstracts**
   - Always pass the **tech LEF first**, followed by standard-cell LEFs and all hard-macro LEFs (SRAMs, PLLs, analog IP, IO pads).
   - A `MISSING_LEF` warning means the viewer substituted a `10 x 10 um` fallback box, which can trigger false `OVERLAP` or `OUT_OF_DIE` errors—resolve `MISSING_LEF` before trusting geometric checks.

2. **Tracks & GCell Grids**
   - Verify `UNITS DISTANCE MICRONS` matches across your DEF and LEFs.
   - Double-check exported DEF includes routing tracks and GCell grids (in ICC2: `write_def -include {rows tracks blockages bounds specialnets}`) when diagnosing alignment issues between PnR tools.

3. **Non-Default Rules (NDRs) & Multi-Cut Vias**
   - Keep clock/critical-net NDR definitions and multi-cut via rules intact in your PnR database and tech LEF. When inspecting congestion channels around macros, ensure macro halos account for double-width/double-spacing clock trunks and multi-cut via enclosures.

4. **Halos vs. Partial Blockages**
   - **Hard halos** trigger `HALO_VIOLATION` (`ERROR`); **soft halos** trigger `WARNING`.
   - **Partial placement blockages** (density screens) are intentionally **not** flagged as `BLOCKAGE_VIOLATION` errors because cells are legally allowed inside them up to the target density cap. Use them to control congestion around macro corners and narrow channels without breaking CI.

5. **Rectilinear Dies**
   - L-shaped, notched, and stepped `DIEAREA` polygons are checked accurately against the full polygon boundary (`OUT_OF_DIE` and `PIN_OUT_OF_DIE`), not just the bounding box. Always inspect notch corners for tight macro clearance and pin access.

6. **Large Designs & Performance**
   - QA checks run in $O(N \log N)$ via sweep-line pruning, so even large DEF files check quickly.
   - For headless PNG exports on very dense blocks, pass `--no-labels` to reduce rendering overhead and keep images readable.
   - The web viewer intentionally caps rendered signal net flightlines (first 1,500 nets) to keep browser pan/zoom responsive. For macro-only floorplan reviews, dump a lighter checkpoint DEF or toggle flightlines off.

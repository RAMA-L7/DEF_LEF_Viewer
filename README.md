# DEF/LEF Macro & Floorplan Viewer

An interactive Python application and CLI QA tool to **visualize VLSI DEF and LEF macro placements, standard cells, I/O pins, halos, blockages, rows, and power grids** for ASIC/SoC floorplans. Built with **Tkinter** and **Matplotlib** (batched `PatchCollection`, spatial-grid hit-testing, and zoom-dependent LOD rendering).

---

## Features

- **IEEE DEF & Multi-LEF Support (`.def`, `.def.gz`, `.lef`, `.lef.gz`)**:
  - Streaming parser supporting plain and gzipped DEF/LEF files, `#` comments, negative coordinates, and multi-line statements.
  - Load one or multiple LEF files (tech, stdcell, macro/IO LEFs) with `CLASS` (`BLOCK`, `PAD`, `CORE`), `ORIGIN`, `SIZE`, `SYMMETRY`, `PIN` port shapes (`RECT` + `POLYGON`), `OBS` obstructions, plus `parse_lef_library()` for `SITE` and tech `LAYER` (`TYPE`, `DIRECTION`, `PITCH`, `WIDTH`).
  - Parse `DESIGN`, `UNITS DISTANCE MICRONS`, rectilinear `DIEAREA`, `COMPONENTS` (`PLACED`, `FIXED`, `COVER`, `UNPLACED`, `+ HALO [SOFT]`), `PINS` (multi-`PORT`, `+ LAYER` rects/polygons), `ROWS`, `TRACKS`, `GCELLGRID`, `VIAS`, `NONDEFAULTRULES`, `BLOCKAGES`, `REGIONS`, `GROUPS`, routed signal `NETS` (`+ ROUTED`/`+ FIXED`), and full `SPECIALNETS` (`+ RECT`, `+ SHAPE STRIPE|RING|FOLLOWPIN`).
  - Full 8-orientation transforms (`N`, `S`, `E`, `W`, `FN`, `FS`, `FE`, `FW`) with LEF `ORIGIN` offsets and pin-1 corner orientation markers.
- **GPU-Accelerated WebGL2 & Interactive Inspection**:
  - Dual-layer web viewport: **WebGL2 instanced quad shader** (`drawArraysInstanced`) fed by a compact binary `Float32Array` API (`/api/scene/<scene_id>.bin`, 32 bytes/instance, LRU cached) paired with a transparent **Canvas 2D HUD overlay** (with automatic Canvas 2D fallback).
  - Background threaded loading, native file browse dialogs (multi-LEF), Quickstart modal, and composited PNG export.
  - Smooth cursor-centered **scroll zoom**, **right/middle mouse drag pan**, **Fit Die**, **Zoom to Selection**, and **`r` reset view**.
  - **Incremental Layer Control Sidebar**: toggle Die, Rows, Regions, Blockages, Placed/Fixed/Unplaced macros, Standard Cells (`CLASS CORE`), **Density Heatmap**, **Routing Tracks**, **Routed Signal Wires**, Halos, Macro LEF Pins/OBS, I/O Pin directions, Net Flightlines (fan-in/fan-out for selected macro/pin), SpecialNets, QA overlays, LOD Labels, and individual metal layers (`M1`–`M10`).
  - **Click Inspector & Wildcard Search**: glob (`*FIFO*`, `lan_en[*]`) or substring search, click-to-inspect in **both DBU and µm**.
  - **Interactive Ruler with Edge/Corner Snap**: measure `Δx`, `Δy`, and Euclidean distance in µm and DBU.
- **Automated Floorplan QA, Determinism & Headless CI Mode**:
  - Vectorized `numpy` `searchsorted` sweep-line checks for **macro overlaps** (`OVERLAP`), summarized **standard-cell overlaps** (`STDCELL_OVERLAP`), **halo violations**, **placement blockage violations**, **out-of-die macros/pins** (including concave L-shape dies), **unplaced components/pins**, and **missing LEF definitions**.
  - 100% deterministic issue ordering and JSON serialization (`--summary`), plus **QA severity filters** (`All` / `Errors` / `Warnings`) in the web UI.
  - Computes die area ($\text{mm}^2$), separate macro vs. standard-cell utilization %, and pin breakdowns by direction, die side, and metal layer.
  - Ready-to-use PnR integration hooks in [`eda_integrations/`](eda_integrations/) (`openroad_hook.tcl`, `innovus_hook.tcl`, `icc2_hook.tcl`, `Makefile.template`) and onboarding docs in [`docs/ENGINEER_GUIDE.md`](docs/ENGINEER_GUIDE.md).

---

## Installation

1. Create and activate a virtual environment (recommended):

```bash
python -m venv .venv
# Linux/Mac
source .venv/bin/activate
# Windows
.venv\Scripts\activate
```

2. Install dependencies (or editable package):

```bash
pip install -r requirements.txt
# or with dev/test tools:
pip install -e ".[dev]"
```

---

## Usage

### Web App (Browser-Based Interactive Viewer)

Start the built-in local web server and open `http://127.0.0.1:8765`:

```bash
python viewer.py --web
# or custom host/port:
def-lef-viewer --web --host 127.0.0.1 --port 8765
```

- Upload `.def`/`.def.gz` and one or more `.lef`/`.lef.gz` files directly in the browser, or load the built-in Square and L-Shape sample floorplans in one click.
- Supports scroll-zoom, drag-pan, glob/substring search, layer & metal-layer toggles, click inspector, snapped ruler, QA jump-to-issue, and PNG export.

### Interactive Desktop GUI (Tkinter)

```bash
python viewer.py
```

Or pre-load files from the command line:

```bash
python viewer.py --def DEF_MACRO1.txt --lef "LEF_2MACRO1 1.txt"
```

Multiple LEF files (including `.lef.gz`) can be passed to `--lef`:

```bash
def-lef-viewer --def design.def.gz --lef tech.lef stdcells.lef macros.lef.gz
```

### Headless CLI (CI & Scripting)

```bash
python viewer.py --def DEF_MACRO1.txt --lef "LEF_2MACRO1 1.txt" --export floorplan.png --summary metrics.json --check
```

- `--check` prints the floorplan summary and exits with code `1` if any `ERROR` issues are found (`--strict` also fails on `WARNING` issues).
- `--summary -` prints the JSON metrics and QA issues directly to stdout.

---

## Controls & Interaction

| Action | Control |
|--------|---------|
| Zoom (cursor-centered) | Mouse scroll wheel |
| Pan | Right or middle mouse drag |
| Fit Die / Reset View | **Fit Die** button or `r` key |
| Inspect Macro / Pin | Left-click on layout |
| Measure Distance | Toggle **Ruler** (with optional **Snap**), click two points (`Esc` clears) |
| Save as PNG | Click **Save PNG...** |

---

## Running Tests

```bash
pytest -v
```

---

## Examples

![L-Shape Die Example](DEF_LEF_L_shape.png)
![Square Die Example](DEF_LEF_square_shape.png)

---

## License

Released under the **MIT License**. See [LICENSE](LICENSE) for details.

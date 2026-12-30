# DEF/LEF Macro & Floorplan Viewer

[![CI](https://github.com/RAMA-L7/DEF_LEF_Viewer/actions/workflows/ci.yml/badge.svg)](https://github.com/RAMA-L7/DEF_LEF_Viewer/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Release](https://img.shields.io/github/v/release/RAMA-L7/DEF_LEF_Viewer?label=release)](https://github.com/RAMA-L7/DEF_LEF_Viewer/releases/tag/v1.0.0)

An open-source, GPU-accelerated Python application, multi-page website, and CLI QA tool to **visualize VLSI DEF and LEF macro placements, standard cells, I/O pins, halos, blockages, rows, routing tracks, and power grids** for ASIC/SoC floorplans. Built with **WebGL2** (browser), **Tkinter/Matplotlib** (desktop), and a vectorized **NumPy** sweep-line QA engine.

![DEF/LEF Floorplan Viewer Live Demo](docs/demo.gif)

---

## Features

- **IEEE DEF & Multi-LEF Support (`.def`, `.def.gz`, `.lef`, `.lef.gz`)**:
  - Streaming parser supporting plain and gzipped DEF/LEF files, `#` comments, negative coordinates, and multi-line statements.
  - Load one or multiple LEF files (tech, stdcell, macro/IO LEFs) with `CLASS` (`BLOCK`, `PAD`, `CORE`), `ORIGIN`, `SIZE`, `SYMMETRY`, `PIN` port shapes (`RECT` + `POLYGON`), `OBS` obstructions, plus `parse_lef_library()` for `SITE` and tech `LAYER` (`TYPE`, `DIRECTION`, `PITCH`, `WIDTH`).
  - Parse `DESIGN`, `UNITS DISTANCE MICRONS`, rectilinear `DIEAREA`, `COMPONENTS` (`PLACED`, `FIXED`, `COVER`, `UNPLACED`, `+ HALO [SOFT]`), `PINS` (multi-`PORT`, `+ LAYER` rects/polygons), `ROWS`, `TRACKS`, `GCELLGRID`, `VIAS`, `NONDEFAULTRULES`, `BLOCKAGES`, `REGIONS`, `GROUPS`, routed signal `NETS` (`+ ROUTED`/`+ FIXED`), and full `SPECIALNETS` (`+ RECT`, `+ SHAPE STRIPE|RING|FOLLOWPIN`).
  - Full 8-orientation transforms (`N`, `S`, `E`, `W`, `FN`, `FS`, `FE`, `FW`) with LEF `ORIGIN` offsets and pin-1 corner orientation markers.
- **GPU-Accelerated WebGL2 & Multi-Page Web Site**:
  - Built-in multi-page site featuring an interactive **Three.js 3D hero** visualization of the silicon die and metal stack alongside a live WebGL2 floorplan viewer:
    - `/` — Landing page with interactive Three.js 3D hero (`hero3dCanvas`)
    - `/features` — WebGL2 architecture, parser fidelity, and QA overview
    - `/benchmarks` — Measured real silicon benchmarks and runtime breakdown
    - `/docs` — Quickstart guide, CLI flags, and PnR Tcl integration hooks
    - `/app` — Live WebGL2 floorplan viewer (also accessible at `/viewer` and `/index.html`)
    - `/api/health` — JSON health check endpoint (`{"status": "ok"}`)
  - Dual-layer web viewport: **WebGL2 instanced quad shader** (`drawArraysInstanced`) fed by a compact binary `Float32Array` API (`/api/scene/<scene_id>.bin`, 32 bytes/instance, LRU cached) paired with a transparent **Canvas 2D HUD overlay** (with automatic Canvas 2D fallback).
  - Background threaded loading, native file browse dialogs (multi-LEF), Quickstart modal, and composited PNG export.
  - Smooth cursor-centered **scroll zoom**, **right/middle mouse drag pan**, **mobile touch gestures** (1-finger pan, 2-finger pinch zoom), **Fit Die**, **Zoom to Selection**, and **`r` reset view**.
  - **Incremental Layer Control Sidebar**: toggle Die, Rows, Regions, Blockages, Placed/Fixed/Unplaced macros, Standard Cells (`CLASS CORE`), **Density Heatmap**, **Routing Tracks**, **Routed Signal Wires**, **Vias** (`--show-vias`), Halos, Macro LEF Pins/OBS, I/O Pin directions, Net Flightlines (fan-in/fan-out for selected macro/pin), SpecialNets, QA overlays, LOD Labels, and individual metal layers (`M1`–`M10`).
  - **Click Inspector & Wildcard Search**: glob (`*FIFO*`, `lan_en[*]`) or substring search, click-to-inspect in **both DBU and µm**.
  - **Interactive Ruler with Edge/Corner Snap**: measure `Δx`, `Δy`, and Euclidean distance in µm and DBU.
- **Automated Floorplan QA, Determinism & Headless CI Mode**:
  - Vectorized `numpy` `searchsorted` sweep-line checks for **macro overlaps** (`OVERLAP`), summarized **standard-cell overlaps** (`STDCELL_OVERLAP`), **halo violations**, **placement blockage violations**, **out-of-die macros/pins** (including concave L-shape dies), **unplaced components/pins**, and **missing LEF definitions**.
  - 100% deterministic issue ordering and JSON serialization (`--summary`), plus **QA severity filters** (`All` / `Errors` / `Warnings`) in the web UI.
  - Computes die area ($\text{mm}^2$), separate macro vs. standard-cell utilization %, and pin breakdowns by direction, die side, and metal layer.
  - Ready-to-use PnR integration hooks in [`eda_integrations/`](eda_integrations/) (`openroad_hook.tcl`, `innovus_hook.tcl`, `icc2_hook.tcl`, `Makefile.template`) and onboarding docs in [`docs/ENGINEER_GUIDE.md`](docs/ENGINEER_GUIDE.md).

---

## Real Silicon Benchmarks

All metrics below are measured directly by the parser, vectorized QA engine, and binary WebGL2 serializer:

| Benchmark | Process / Type | Instances / Cells | Macros | Die Area | I/O Pins | Utilization | Metal Layers | QA Status |
|-----------|----------------|------------------:|-------:|---------:|---------:|------------:|-------------:|-----------|
| **ISPD 2019 `ispd19_test10`** | 32nm Industrial SoC | 899,404 total (899,325 std) | 79 (FIXED) | 4.31 mm² | 3,221 | 23.54% macro / 58.91% std | 9 (`Metal1`–`9`) | 0 Errors • 0 Warnings |
| **OpenROAD `aes_cipher_top`** | 45nm Crypto Core | 156,172 std | — | 0.94 mm² | 388 | 95.53% | 10 (`metal1`–`10`) | 0 Errors • 0 Warnings |
| **OpenROAD `gcd`** | Nangate45 ASIC | 1,858 std | — | — | 54 | 63.39% | `metal2`/`3` | 0 Errors • 0 Warnings |
| **L-Shape (`Def_L 1.txt`)** | Rectilinear Die (6 vertices) | 6 macros | 6 (FIXED) | 0.44 mm² | 15 | 56.17% | — | 0 Errors • 0 Warnings |

> On `ispd19_test10` (134.57 MB DEF, 326 KB LEF, 895,253 signal nets), cold LEF parse takes **0.10 s**, DEF parse takes **30.36 s**, vectorized QA takes **39.59 s**, and binary WebGL2 serialization (28.78 MB buffer) takes **6.31 s**.

### One-Command Reproducibility

Fetch and cache the ISPD 2019 `ispd19_test10` benchmark locally with:

```bash
python scripts/fetch_ispd19.py
```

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

### Web App (Multi-Page Site & Interactive WebGL2 Viewer)

Start the built-in local web server and open `http://127.0.0.1:8765`:

```bash
python viewer.py --web
# or custom host/port:
def-lef-viewer --web --host 127.0.0.1 --port 8765
```

- Browse `/`, `/features`, `/benchmarks`, `/docs`, or jump directly to `/app` for the interactive WebGL2 viewer.
- Upload `.def`/`.def.gz` and one or more `.lef`/`.lef.gz` files directly in the browser, or load the built-in Square, L-Shape, and (when fetched) `ispd19_test10` sample floorplans in one click.
- Supports scroll-zoom, drag-pan, mobile touch gestures (1-finger pan, 2-finger pinch zoom), glob/substring search, layer & metal-layer toggles, click inspector, snapped ruler, QA jump-to-issue, and PNG export.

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

- `--export <path>` supports raster PNG as well as **SVG/PDF vector export** (e.g., `--export floorplan.svg` or `--export floorplan.pdf`).
- `--show-vias` renders parsed DEF/LEF via cuts on exported layouts and interactive views.
- `--check` prints the floorplan summary and exits with code `1` if any `ERROR` issues are found (`--strict` also fails on `WARNING` issues).
- `--summary -` prints the JSON metrics and QA issues directly to stdout.
- `--diff <after.def>` compares `--def <before.def>` against `<after.def>` using `--lef ...` and emits a JSON floorplan diff (moved macros, orientation flips, pin deltas, and utilization delta) to stdout or `--summary <path>`.
- `--guide <file.guide>` parses a routing `.guide` file and prints a congestion summary (JSON/text).

### Web Server Hardening Environment Variables

| Variable | Purpose |
|----------|---------|
| `DEF_LEF_MAX_UPLOAD_MB` | Maximum allowed upload size in MB for `POST /api/analyze` and `POST /api/diff` (returns HTTP `413` when exceeded). |
| `DEF_LEF_API_TOKEN` | Optional API token; when set, protected endpoints require a matching token (returns HTTP `401` when missing or invalid). |
| `DEF_LEF_RATE_LIMIT` | Optional per-client request rate limit for API endpoints. |

---

## Deployment

### Docker

Build and run the containerized web server using the repository `Dockerfile`:

```bash
docker build -t def-lef-viewer .
docker run --rm -p 8765:8765 def-lef-viewer
```

The container exposes the web server and `/api/health` endpoint for readiness checks.

### Render (`render.yaml`)

This repository includes a `render.yaml` Blueprint for one-click deployment on [Render](https://render.com/):

1. Push the repository to GitHub/GitLab.
2. In Render, choose **New + → Blueprint** and select this repository.
3. Render automatically builds from `Dockerfile`, binds to `$PORT`, and monitors `/api/health`.

---

## Controls & Interaction

| Action | Control |
|--------|---------|
| Zoom (cursor-centered) | Mouse scroll wheel |
| Pan (desktop) | Right or middle mouse drag |
| Pan (mobile / touch) | 1-finger drag |
| Pinch Zoom (mobile / touch) | 2-finger pinch |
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

# Changelog

All notable changes to **DEF/LEF Floorplan Viewer** are documented in this file.

## [1.0.0] - 2026-12-30

### Added
- **Multi-Page Branding Website & Offline 3D Hero**: Dedicated `/`, `/features`, `/benchmarks`, `/docs`, and `/app` routes with a vendored local `three.module.js` interactive 3D silicon die & metal stack hero (plus 2D fallback).
- **WebGL2 GPU Engine & Binary API**: Dual-layer viewport using instanced WebGL2 shaders (`drawArraysInstanced`) backed by LRU-cached `Float32Array` buffers (`GET /api/scene/<id>.bin`, 32 bytes/component) and a transparent Canvas 2D HUD overlay.
- **Mobile Touch & UX**: 1-finger touch pan, 2-finger pinch-to-zoom, tap-to-inspect/ruler, live stage progress bar (`GET /api/progress/<job_id>`), Quickstart Guide modal, and QA severity filters (`All`/`Errors`/`Warnings`).
- **Floorplan Diff & Route-Guide Congestion**:
  - `def_lef_viewer/diff.py` (`diff_floorplans`), CLI `--diff`, `POST /api/diff`, desktop **Diff DEFs...**, and canvas ghost-box/movement-arrow overlays.
  - `def_lef_viewer/parsers/guide_parser.py` (`parse_route_guide`), CLI `--guide`, `POST /api/guide`, desktop **Load Guide...**, and translucent congestion heatmap overlay.
- **Advanced-Node DEF/LEF Fidelity**: Streaming `.gz` parsers for `TRACKS`, `GCELLGRID`, `VIAS`, `NONDEFAULTRULES`, routed signal `NETS`, full `SPECIALNETS`, multi-`PORT` pins, `POLYGON` shapes, `LEF` `ORIGIN`, `SITE`, and tech `LAYER` (`parse_lef_library`).
- **Deterministic Vectorized QA & Columnar Helpers**: `numpy`-accelerated sweep-line checks (`OVERLAP`, summarized `STDCELL_OVERLAP`, `HALO_VIOLATION`, `BLOCKAGE_VIOLATION`, `OUT_OF_DIE`, `PIN_OUT_OF_DIE`, `MISSING_LEF`) and `def_lef_viewer/checks/vectorized.py`.
- **PnR Integrations & Deployment**: `eda_integrations/` (`openroad_hook.tcl`, `innovus_hook.tcl`, `icc2_hook.tcl`, `Makefile.template`), `docs/ENGINEER_GUIDE.md`, `scripts/fetch_ispd19.py`, `Dockerfile`, `.dockerignore`, `render.yaml`, and CI `docker-build` smoke check.
- **Server Hardening**: Configurable `DEF_LEF_MAX_UPLOAD_MB` (`413`), optional `DEF_LEF_API_TOKEN` (`401`), and per-IP rate limiting via `DEF_LEF_RATE_LIMIT` (`429`).

### Verified
- `39 passed, 1 deselected` (`pytest -v -m "not slow"`).
- Official **ISPD 2019 `ispd19_test10`** benchmark: `899,404` instances (`79` `FIXED` macros, `899,325` `PLACED` stdcells), `3,221` pins, `9` metal layers, `4.31473 mm²`, `0` errors / `0` warnings.
- OpenROAD **`aes_cipher_top`** (`156,172` stdcells, `10` metal layers, `~1.23 GHz`, `0` errors) and **`gcd`** (`1,858` stdcells, `0` errors).

"""Scale benchmarks, determinism checks, and overlay parity tests."""

from __future__ import annotations

import json
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from def_lef_viewer.checks.floorplan import analyze_floorplan
from def_lef_viewer.model import DefData, LayerRect, MacroDef, Net, Rect, TrackGrid
from def_lef_viewer.parsers import parse_def, parse_lef
from def_lef_viewer.render.plotter import LayerVisibility, apply_visibility, draw_scene
from def_lef_viewer.web.server import serialize_floorplan

ROOT = Path(__file__).resolve().parent.parent


def _write_synthetic_lef(path: Path) -> None:
    lines = [
        "VERSION 5.8 ;",
        "BUSBITCHARS \"[]\" ;",
        "DIVIDERCHAR \"/\" ;",
        "UNITS",
        "  DATABASE MICRONS 1000 ;",
        "END UNITS",
        "MACRO INV_X1",
        "  CLASS CORE ;",
        "  ORIGIN 0 0 ;",
        "  SIZE 1.0 BY 2.0 ;",
        "  PIN A",
        "    DIRECTION INPUT ;",
        "    PORT",
        "      LAYER M1 ;",
        "        RECT 0.1 0.1 0.3 0.3 ;",
        "    END",
        "  END A",
        "  PIN Y",
        "    DIRECTION OUTPUT ;",
        "    PORT",
        "      LAYER M1 ;",
        "        RECT 0.7 0.1 0.9 0.3 ;",
        "    END",
        "  END Y",
        "END INV_X1",
        "MACRO MEM_BLK",
        "  CLASS BLOCK ;",
        "  ORIGIN 0 0 ;",
        "  SIZE 40.0 BY 40.0 ;",
        "  PIN CLK",
        "    DIRECTION INPUT ;",
        "    PORT",
        "      LAYER M2 ;",
        "        RECT 1.0 1.0 2.0 2.0 ;",
        "    END",
        "  END CLK",
        "END MEM_BLK",
        "END LIBRARY",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_synthetic_def(path: Path, num_stdcells: int = 50_000, num_macros: int = 8) -> None:
    total = num_stdcells + num_macros
    cols = 250
    step_x = 1200  # 1.2 um
    step_y = 2500  # 2.5 um
    die_w = max(cols * step_x + 200_000, 600_000)
    die_h = max(((num_stdcells // cols) + 10) * step_y + 200_000, 750_000)

    lines = [
        "VERSION 5.8 ;",
        "DESIGN synth_50k ;",
        "UNITS DISTANCE MICRONS 1000 ;",
        f"DIEAREA ( 0 0 ) ( {die_w} {die_h} ) ;",
        f"COMPONENTS {total} ;",
    ]
    for i in range(num_macros):
        mx = 10_000 + (i % 4) * 60_000
        my = die_h - 60_000 - (i // 4) * 60_000
        lines.append(f"- u_mem_{i} MEM_BLK + FIXED ( {mx} {my} ) N ;")

    for i in range(num_stdcells):
        cx = 10_000 + (i % cols) * step_x
        cy = 10_000 + (i // cols) * step_y
        lines.append(f"- u_cell_{i} INV_X1 + PLACED ( {cx} {cy} ) N ;")

    lines.append("END COMPONENTS")
    lines.append("END DESIGN")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_scale_benchmark_50k_stdcells_8_macros(tmp_path: Path) -> None:
    lef_path = tmp_path / "synth.lef"
    def_path = tmp_path / "synth_50k.def"
    _write_synthetic_lef(lef_path)
    _write_synthetic_def(def_path, num_stdcells=50_000, num_macros=8)

    t0 = time.perf_counter()
    macros = parse_lef(lef_path)
    def_data = parse_def(def_path)
    t_parse = time.perf_counter() - t0

    t1 = time.perf_counter()
    report = analyze_floorplan(def_data, macros)
    t_analyze = time.perf_counter() - t1

    t2 = time.perf_counter()
    payload = serialize_floorplan(def_data, macros, report)
    t_serialize = time.perf_counter() - t2

    total_elapsed = t_parse + t_analyze + t_serialize
    print(
        f"\n[Benchmark 50k+8] parse={t_parse:.3f}s "
        f"analyze={t_analyze:.3f}s serialize={t_serialize:.3f}s total={total_elapsed:.3f}s"
    )

    assert len(def_data.components) == 50_008
    assert report.metrics.macro_count == 8
    assert report.metrics.stdcell_count == 50_000
    assert payload["design"] == "synth_50k"
    assert payload["component_count"] == 50_008
    assert len(payload["components"]) == 8
    assert "density_grid" in payload
    assert payload.get("binary_url", "").endswith(".bin")
    assert total_elapsed < 30.0


def test_analyze_floorplan_determinism() -> None:
    lef_path = ROOT / "LEF_2MACRO1 1.txt"
    macros = parse_lef(lef_path)

    for def_name in ("DEF_MACRO1.txt", "Def_L 1.txt"):
        def_path = ROOT / def_name
        d1 = parse_def(def_path)
        d2 = parse_def(def_path)
        r1 = analyze_floorplan(d1, macros).to_dict()
        r2 = analyze_floorplan(d2, macros).to_dict()
        assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)


def test_plotter_new_overlay_toggles_and_empty_stdcells() -> None:
    def_data = DefData(
        design="overlay_test",
        units=1000,
        die_polygon=[(0, 0), (100_000, 100_000)],
        tracks=[
            TrackGrid(direction="X", start=0, num_tracks=500, step=200, layers=("M1",)),
            TrackGrid(direction="Y", start=0, num_tracks=500, step=200, layers=("M2",)),
        ],
        nets=[
            Net(
                name="sig0",
                shapes=[
                    LayerRect(layer="M1", rect=Rect(10_000, 10_000, 10_500, 50_000)),
                    LayerRect(layer="M2", rect=Rect(10_000, 50_000, 60_000, 50_500)),
                ],
            )
        ],
    )
    macros: dict[str, MacroDef] = {}

    fig, ax = plt.subplots(figsize=(6, 6))
    try:
        vis = LayerVisibility()
        assert vis.tracks is False
        assert vis.routed_nets is False
        assert vis.density_heatmap is False

        scene = draw_scene(ax, def_data, macros, visibility=vis)
        # Empty stdcells -> density heatmap gracefully skipped
        assert "density_heatmap" not in scene.layer_artists

        # Tracks & routed nets exist in metal_artists and start hidden
        assert "M1" in scene.metal_artists
        for kind, art in scene.metal_artists["M1"]:
            if kind in ("tracks", "routed_nets"):
                assert not art.get_visible()

        # Enable overlays incrementally
        vis.tracks = True
        vis.routed_nets = True
        apply_visibility(scene, vis)
        for kind, art in scene.metal_artists["M1"]:
            if kind in ("tracks", "routed_nets"):
                assert art.get_visible()
    finally:
        plt.close(fig)

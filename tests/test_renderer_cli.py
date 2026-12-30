"""Tests for batched renderer, spatial index, incremental updates, CLI, and GUI interactions."""

import json
from pathlib import Path
from types import SimpleNamespace

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from def_lef_viewer.checks.floorplan import analyze_floorplan
from def_lef_viewer.cli import main
from def_lef_viewer.parsers import parse_def, parse_lef
from def_lef_viewer.render.plotter import (
    LayerVisibility,
    apply_visibility,
    draw_scene,
    matches_query,
    update_highlights,
    update_lod,
)
from def_lef_viewer.ui.app import DefLefViewerApp

ROOT = Path(__file__).resolve().parent.parent


def test_draw_scene_spatial_grid_snap_and_incremental_updates() -> None:
    macros = parse_lef(ROOT / "LEF_2MACRO1 1.txt")
    d = parse_def(ROOT / "DEF_MACRO1.txt")
    rep = analyze_floorplan(d, macros)

    fig, ax = plt.subplots(figsize=(10, 8))
    scene = draw_scene(ax, d, macros, visibility=LayerVisibility(), issues=rep.issues)
    xlim = ax.get_xlim()
    ylim = ax.get_ylim()

    unplaced_items = [it for it in scene.items if it.kind == "component" and it.details["Status"] == "UNPLACED"]
    assert len(unplaced_items) == 1
    ub = unplaced_items[0].bbox
    assert xlim[0] <= ub.x0 and ub.x1 <= xlim[1]
    assert ylim[0] <= ub.y0 and ub.y1 <= ylim[1]

    placed_item = next(it for it in scene.items if it.kind == "component" and it.details["Status"] == "PLACED")
    cx, cy = placed_item.bbox.center
    hit = scene.hit_test(cx, cy, pin_tol=1000.0)
    assert hit is not None and hit.name == placed_item.name

    # Snap near lower-left corner of placed macro
    snapped = scene.snap_point(placed_item.bbox.x0 + 50, placed_item.bbox.y0 + 50, tol=500.0)
    assert snapped == (placed_item.bbox.x0, placed_item.bbox.y0)

    # Incremental visibility & highlight updates
    vis = LayerVisibility(placed=False)
    apply_visibility(scene, vis)
    assert all(not a.get_visible() for a in scene.layer_artists["placed"])

    update_highlights(ax, scene, d, search_query="*FIFO*", selected_name=placed_item.name)
    assert scene.highlight_artist is not None

    update_lod(ax, scene, show_labels=False)
    assert all(not e.artist.get_visible() for e in scene.labels if e.artist is not None)
    plt.close(fig)


def test_matches_query_glob_and_substring() -> None:
    assert matches_query("fifo_top0/U0_FIFO_MEM", "fifo")
    assert matches_query("lan_en[12]", "lan_en[*]")
    assert not matches_query("spi_miso", "lan_en[*]")


def test_headless_cli_export_summary_and_check(tmp_path: Path) -> None:
    png_out = tmp_path / "floorplan.png"
    json_out = tmp_path / "summary.json"
    rc = main(
        [
            "--def",
            str(ROOT / "DEF_MACRO1.txt"),
            "--lef",
            str(ROOT / "LEF_2MACRO1 1.txt"),
            "--export",
            str(png_out),
            "--dpi",
            "100",
            "--summary",
            str(json_out),
            "--check",
        ]
    )
    assert rc == 0
    assert png_out.is_file() and png_out.stat().st_size > 1000
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["metrics"]["design"] == "rp_top_top"
    assert data["summary"]["errors"] == 0

    rc_strict = main(
        [
            "--def",
            str(ROOT / "DEF_MACRO1.txt"),
            "--lef",
            str(ROOT / "LEF_2MACRO1 1.txt"),
            "--check",
            "--strict",
        ]
    )
    assert rc_strict == 1


def test_gui_interactions_zoom_pan_ruler_and_search() -> None:
    import tkinter as tk
    import pytest

    try:
        app = DefLefViewerApp(
            def_path=str(ROOT / "Def_L 1.txt"),
            lef_paths=[str(ROOT / "LEF_2MACRO1 1.txt")],
        )
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")
    try:
        app.update_idletasks()
        assert app.scene is not None
        init_xlim = app.ax.get_xlim()

        # Scroll zoom in
        cx = (init_xlim[0] + init_xlim[1]) * 0.5
        cy = (app.ax.get_ylim()[0] + app.ax.get_ylim()[1]) * 0.5
        app._on_scroll(SimpleNamespace(inaxes=app.ax, xdata=cx, ydata=cy, button="up"))
        zoomed_xlim = app.ax.get_xlim()
        assert (zoomed_xlim[1] - zoomed_xlim[0]) < (init_xlim[1] - init_xlim[0])

        # Key reset restores default bounds
        app._on_key_press(SimpleNamespace(key="r"))
        assert app.ax.get_xlim() == app.scene.default_xlim

        # Glob search populates listbox
        app.search_var.set("*FIFO_MEM")
        app._apply_search()
        assert app.search_list.size() == 4

        # Ruler freehand two-click measurement updates inspector
        app._ruler_snap.set(False)
        app._toggle_ruler()
        assert app._ruler_mode is True
        app._on_mouse_press(SimpleNamespace(inaxes=app.ax, button=1, xdata=0.0, ydata=0.0))
        app._on_mouse_press(SimpleNamespace(inaxes=app.ax, button=1, xdata=2000.0, ydata=0.0))
        assert "1.000 um" in app.inspector_text.get("1.0", "end")

        # Ruler snap snaps to U2_FIFO_MEM lower-left corner (2800, 1800)
        app._ruler_snap.set(True)
        app._on_mouse_press(SimpleNamespace(inaxes=app.ax, button=1, xdata=2700.0, ydata=1700.0))
        assert app._ruler_p1 == (2800, 1800)

        # Background threaded reload switches designs via queue cleanly
        import time
        app.def_entry.delete(0, "end")
        app.def_entry.insert(0, str(ROOT / "DEF_MACRO1.txt"))
        app.load_from_entries()
        deadline = time.time() + 5.0
        while app._loading and time.time() < deadline:
            app.update()
            time.sleep(0.02)
        assert not app._loading
        assert len(app.scene.items) == 64
    finally:
        app.destroy()

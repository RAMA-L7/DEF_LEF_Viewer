"""Tests for via/cut-layer visualization and SVG/PDF vector export."""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from def_lef_viewer.cli import main
from def_lef_viewer.model import DefData, LayerRect, Net, Rect, ViaDef
from def_lef_viewer.render.plotter import LayerVisibility, apply_visibility, draw_scene

ROOT = Path(__file__).resolve().parent.parent


def test_via_rendering_defined_and_fallback_and_visibility_toggle() -> None:
    def_data = DefData(
        design="via_test",
        units=1000,
        die_polygon=[(0, 0), (10000, 0), (10000, 10000), (0, 10000)],
        vias={
            "VIA1_2": ViaDef(
                name="VIA1_2",
                layers=(
                    LayerRect("M1", Rect(-100, -100, 100, 100)),
                    LayerRect("V1", Rect(-50, -50, 50, 50)),
                    LayerRect("M2", Rect(-120, -120, 120, 120)),
                ),
            )
        },
        nets=[
            Net(name="sig0", vias=[("VIA1_2", 2000, 3000), ("UNKNOWN_VIA", 5000, 6000)]),
        ],
        specialnets=[
            Net(name="VDD", is_special=True, vias=[("VIA1_2", 8000, 8000)]),
        ],
    )

    fig, ax = plt.subplots(figsize=(6, 6))
    try:
        scene = draw_scene(ax, def_data, {}, visibility=LayerVisibility(vias=True))
        assert "vias" in scene.layer_artists
        assert len(scene.layer_artists["vias"]) == 1
        via_collection = scene.layer_artists["vias"][0]
        assert via_collection.get_visible() is True
        # 3 rects from defined VIA1_2 (sig0) + 1 fallback marker (sig0) + 3 rects from VIA1_2 (VDD)
        assert len(via_collection.get_paths()) == 7

        apply_visibility(scene, LayerVisibility(vias=False))
        assert via_collection.get_visible() is False

        apply_visibility(scene, LayerVisibility(vias=True))
        assert via_collection.get_visible() is True
    finally:
        plt.close(fig)


def test_via_rendering_default_hidden() -> None:
    def_data = DefData(
        design="via_default_hidden",
        units=1000,
        die_polygon=[(0, 0), (5000, 5000)],
        nets=[Net(name="n1", vias=[("MISSING_VIA", 1000, 1000)])],
    )
    fig, ax = plt.subplots(figsize=(4, 4))
    try:
        scene = draw_scene(ax, def_data, {})
        assert "vias" in scene.layer_artists
        assert all(not a.get_visible() for a in scene.layer_artists["vias"])
    finally:
        plt.close(fig)


def test_cli_export_svg_pdf_and_show_vias(tmp_path: Path) -> None:
    svg_out = tmp_path / "floorplan.svg"
    pdf_out = tmp_path / "floorplan.pdf"

    rc_svg = main(
        [
            "--def",
            str(ROOT / "DEF_MACRO1.txt"),
            "--lef",
            str(ROOT / "LEF_2MACRO1 1.txt"),
            "--export",
            str(svg_out),
            "--show-vias",
        ]
    )
    assert rc_svg == 0
    assert svg_out.is_file() and svg_out.stat().st_size > 1000
    svg_text = svg_out.read_text(encoding="utf-8")
    assert "<svg" in svg_text

    rc_pdf = main(
        [
            "--def",
            str(ROOT / "DEF_MACRO1.txt"),
            "--lef",
            str(ROOT / "LEF_2MACRO1 1.txt"),
            "--export",
            str(pdf_out),
            "--show-vias",
        ]
    )
    assert rc_pdf == 0
    assert pdf_out.is_file() and pdf_out.stat().st_size > 1000
    assert pdf_out.read_bytes().startswith(b"%PDF")

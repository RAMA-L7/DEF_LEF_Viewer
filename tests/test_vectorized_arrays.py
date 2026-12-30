"""Tests for columnar NumPy component packing and fast DEF coordinate scanning."""

from __future__ import annotations

import gzip
from pathlib import Path

import numpy as np

from def_lef_viewer.checks.floorplan import analyze_floorplan
from def_lef_viewer.checks.vectorized import (
    STATUS_FIXED,
    STATUS_PLACED,
    STATUS_UNPLACED,
    ColumnarComponents,
    fast_overlap_counts_columnar,
    fast_scan_component_coords,
    pack_components_columnar,
)
from def_lef_viewer.model import Component, DefData, MacroDef, component_bbox
from def_lef_viewer.parsers import parse_def, parse_lef

ROOT = Path(__file__).resolve().parent.parent


def test_pack_components_columnar_macro1() -> None:
    macros = parse_lef(ROOT / "LEF_2MACRO1 1.txt")
    def_data = parse_def(ROOT / "DEF_MACRO1.txt")
    cols = pack_components_columnar(def_data, macros)

    assert isinstance(cols, ColumnarComponents)
    assert len(cols) == 6
    assert cols.x0.flags.c_contiguous
    assert cols.y0.flags.c_contiguous
    assert cols.x1.flags.c_contiguous
    assert cols.y1.flags.c_contiguous
    assert cols.is_stdcell.flags.c_contiguous
    assert cols.status_code.flags.c_contiguous
    assert cols.is_stdcell.dtype == np.bool_
    assert cols.status_code.dtype == np.uint8

    assert not np.any(cols.is_stdcell)
    assert cols.status_code[0] == STATUS_UNPLACED
    assert np.isnan(cols.x0[0]) and np.isnan(cols.y0[0])
    assert cols.status_code[1] == STATUS_PLACED
    assert np.all(cols.status_code[2:] == STATUS_FIXED)

    for i, comp in enumerate(def_data.components):
        bbox = component_bbox(comp, macros, def_data.units)
        if bbox is None:
            assert np.isnan(cols.x0[i]) and np.isnan(cols.y1[i])
        else:
            np.testing.assert_allclose(cols.x0[i], bbox.x0)
            np.testing.assert_allclose(cols.y0[i], bbox.y0)
            np.testing.assert_allclose(cols.x1[i], bbox.x1)
            np.testing.assert_allclose(cols.y1[i], bbox.y1)


def test_pack_components_columnar_def_l() -> None:
    macros = parse_lef(ROOT / "LEF_2MACRO1 1.txt")
    def_data = parse_def(ROOT / "Def_L 1.txt")
    cols = pack_components_columnar(def_data, macros, dtype=np.float32)

    assert len(cols) == 6
    assert cols.x0.dtype == np.float32
    assert np.all(cols.status_code == STATUS_FIXED)
    assert np.all(np.isfinite(cols.x0))
    assert np.all(np.isfinite(cols.x1))
    assert np.all(cols.x1 > cols.x0)
    assert np.all(cols.y1 > cols.y0)


def test_pack_components_columnar_stdcell_and_orient() -> None:
    macros = {
        "INV": MacroDef(name="INV", width_um=2.0, height_um=4.0, macro_class="CORE"),
    }
    def_data = DefData(
        design="stdcell_test",
        units=1000,
        components=[
            Component(inst="c0", cell="INV", status="PLACED", x=1000, y=2000, orient="N"),
            Component(inst="c1", cell="INV", status="PLACED", x=5000, y=6000, orient="E"),
        ],
    )
    cols = pack_components_columnar(def_data, macros)
    assert np.all(cols.is_stdcell)
    np.testing.assert_allclose(cols.x1 - cols.x0, [2000.0, 4000.0])
    np.testing.assert_allclose(cols.y1 - cols.y0, [4000.0, 2000.0])


def test_fast_scan_component_coords_samples() -> None:
    xs_sq, ys_sq, total_sq = fast_scan_component_coords(ROOT / "DEF_MACRO1.txt")
    assert total_sq == 6
    assert xs_sq.shape == (5,)
    assert ys_sq.shape == (5,)
    assert xs_sq.flags.c_contiguous and ys_sq.flags.c_contiguous
    d_sq = parse_def(ROOT / "DEF_MACRO1.txt")
    expected_sq = [(c.x, c.y) for c in d_sq.components if c.status != "UNPLACED"]
    np.testing.assert_allclose(xs_sq, [p[0] for p in expected_sq])
    np.testing.assert_allclose(ys_sq, [p[1] for p in expected_sq])

    xs_l, ys_l, total_l = fast_scan_component_coords(ROOT / "Def_L 1.txt")
    assert total_l == 6
    assert xs_l.shape == (6,)
    assert ys_l.shape == (6,)
    d_l = parse_def(ROOT / "Def_L 1.txt")
    expected_l = [(c.x, c.y) for c in d_l.components if c.status != "UNPLACED"]
    np.testing.assert_allclose(xs_l, [p[0] for p in expected_l])
    np.testing.assert_allclose(ys_l, [p[1] for p in expected_l])


def test_fast_scan_component_coords_gzip(tmp_path: Path) -> None:
    def_gz = tmp_path / "synthetic_stdcells.def.gz"
    lines = [
        "VERSION 5.8 ;",
        "DESIGN synth ;",
        "UNITS DISTANCE MICRONS 1000 ;",
        "COMPONENTS 202 ;",
        "- u_unplaced INV + UNPLACED ;",
    ]
    expected_x: list[float] = []
    expected_y: list[float] = []
    for i in range(200):
        x = i * 100
        y = (i % 10) * 500
        expected_x.append(float(x))
        expected_y.append(float(y))
        lines.append(f"- u_{i} INV + PLACED ( {x} {y} ) N ;")
    # Multi-line placement entry with comment
    expected_x.append(999.0)
    expected_y.append(888.0)
    lines.extend(
        [
            "- u_multiline BLK # trailing comment",
            "  + FIXED ( 999 888 ) S",
            "  + HALO 10 10 10 10 ;",
            "END COMPONENTS",
            "NETS 1 ;",
            "- n0 ( u_0 A ) ;",
            "END NETS",
        ]
    )
    with gzip.open(def_gz, "wt", encoding="utf-8") as gz:
        gz.write("\n".join(lines) + "\n")

    xs, ys, total = fast_scan_component_coords(def_gz, dtype=np.float32)
    assert total == 202
    assert xs.dtype == np.float32
    assert ys.dtype == np.float32
    assert xs.shape == (201,)
    assert ys.shape == (201,)
    assert xs.flags.c_contiguous and ys.flags.c_contiguous
    np.testing.assert_allclose(xs, expected_x)
    np.testing.assert_allclose(ys, expected_y)


def test_fast_overlap_counts_columnar_known_cases() -> None:
    macros = {
        "MAC": MacroDef(name="MAC", width_um=10.0, height_um=10.0, macro_class="BLOCK"),
        "STD": MacroDef(name="STD", width_um=2.0, height_um=2.0, macro_class="CORE"),
    }
    def_data = DefData(
        design="overlap_known",
        units=1000,
        components=[
            # Macro-macro overlap: m0 and m1 overlap on [5000,10000]x[0,10000]
            Component(inst="m0", cell="MAC", status="FIXED", x=0, y=0, orient="N"),
            Component(inst="m1", cell="MAC", status="PLACED", x=5000, y=0, orient="N"),
            # Touching edge only: m2 touches m1 at x=15000 (not an overlap)
            Component(inst="m2", cell="MAC", status="PLACED", x=15000, y=0, orient="N"),
            # Unplaced component must be ignored
            Component(inst="m_unplaced", cell="MAC", status="UNPLACED", x=0, y=0, orient="N"),
            # Stdcell s0 overlaps both m0 and m1 (2 macro_stdcell overlaps)
            Component(inst="s0", cell="STD", status="PLACED", x=8500, y=1000, orient="N"),
            # Stdcell s1 overlaps s0 (1 stdcell_stdcell) and both m0 and m1 (2 macro_stdcell)
            Component(inst="s1", cell="STD", status="PLACED", x=9500, y=1500, orient="N"),
            # Stdcell s2 overlaps m2 only (1 macro_stdcell)
            Component(inst="s2", cell="STD", status="PLACED", x=16000, y=1000, orient="N"),
        ],
    )
    cols = pack_components_columnar(def_data, macros)
    counts = fast_overlap_counts_columnar(cols)
    assert counts == {
        "macro_macro": 1,
        "macro_stdcell": 5,
        "stdcell_stdcell": 1,
        "total": 7,
    }
    # Small chunk_size must yield identical counts
    assert fast_overlap_counts_columnar(cols, chunk_size=2) == counts


def test_fast_overlap_counts_columnar_clean_and_edge_cases() -> None:
    empty = ColumnarComponents(
        x0=np.array([], dtype=np.float64),
        y0=np.array([], dtype=np.float64),
        x1=np.array([], dtype=np.float64),
        y1=np.array([], dtype=np.float64),
        is_stdcell=np.array([], dtype=np.bool_),
        status_code=np.array([], dtype=np.uint8),
    )
    assert fast_overlap_counts_columnar(empty) == {
        "macro_macro": 0,
        "macro_stdcell": 0,
        "stdcell_stdcell": 0,
        "total": 0,
    }

    macros = {
        "MAC": MacroDef(name="MAC", width_um=10.0, height_um=10.0, macro_class="BLOCK"),
        "STD": MacroDef(name="STD", width_um=2.0, height_um=2.0, macro_class="CORE"),
    }
    clean = DefData(
        design="clean",
        units=1000,
        components=[
            Component(inst="m0", cell="MAC", status="FIXED", x=0, y=0, orient="N"),
            Component(inst="m1", cell="MAC", status="FIXED", x=10000, y=0, orient="N"),
            Component(inst="s0", cell="STD", status="PLACED", x=20000, y=0, orient="N"),
            Component(inst="s1", cell="STD", status="PLACED", x=22000, y=0, orient="N"),
            Component(inst="u0", cell="STD", status="UNPLACED", x=0, y=0, orient="N"),
        ],
    )
    assert fast_overlap_counts_columnar(pack_components_columnar(clean, macros)) == {
        "macro_macro": 0,
        "macro_stdcell": 0,
        "stdcell_stdcell": 0,
        "total": 0,
    }


def test_fast_overlap_counts_columnar_matches_analyze_floorplan() -> None:
    macros = {
        "MAC": MacroDef(name="MAC", width_um=10.0, height_um=10.0, macro_class="BLOCK"),
        "INV": MacroDef(name="INV", width_um=2.0, height_um=4.0, macro_class="CORE"),
    }
    def_data = DefData(
        design="mixed_agreement",
        units=1000,
        die_polygon=[(0, 0), (100_000, 0), (100_000, 100_000), (0, 100_000)],
        components=[
            Component(inst="m0", cell="MAC", status="FIXED", x=0, y=0, orient="N"),
            Component(inst="m1", cell="MAC", status="FIXED", x=8000, y=0, orient="N"),
            Component(inst="m2", cell="MAC", status="PLACED", x=4000, y=6000, orient="E"),
            Component(inst="m_unp", cell="MAC", status="UNPLACED", x=0, y=0, orient="N"),
            Component(inst="s0", cell="INV", status="PLACED", x=1000, y=1000, orient="N"),
            Component(inst="s1", cell="INV", status="PLACED", x=2000, y=2000, orient="N"),
            Component(inst="s2", cell="INV", status="PLACED", x=3000, y=3000, orient="E"),
            Component(inst="s3", cell="INV", status="PLACED", x=50000, y=50000, orient="N"),
            Component(inst="s4", cell="INV", status="PLACED", x=51000, y=51000, orient="N"),
        ],
    )
    cols = pack_components_columnar(def_data, macros)
    counts = fast_overlap_counts_columnar(cols)

    report = analyze_floorplan(def_data, macros)
    # Count individual overlap issues emitted by analyze_floorplan (below summary threshold)
    ref_macro_macro = 0
    ref_macro_stdcell = 0
    ref_stdcell_stdcell = 0
    comp_is_std = {c.inst: (macros[c.cell].macro_class == "CORE") for c in def_data.components}
    for iss in report.issues:
        if iss.code == "STDCELL_OVERLAP":
            ref_stdcell_stdcell += 1
        elif iss.code == "OVERLAP":
            a_std = comp_is_std[iss.entities[0]]
            b_std = comp_is_std[iss.entities[1]]
            if a_std or b_std:
                ref_macro_stdcell += 1
            else:
                ref_macro_macro += 1

    assert counts == {
        "macro_macro": ref_macro_macro,
        "macro_stdcell": ref_macro_stdcell,
        "stdcell_stdcell": ref_stdcell_stdcell,
        "total": ref_macro_macro + ref_macro_stdcell + ref_stdcell_stdcell,
    }

"""Unit tests for automated floorplan QA checks and metrics."""

from pathlib import Path

from def_lef_viewer.checks.floorplan import analyze_floorplan
from def_lef_viewer.model import Blockage, Component, DefData, MacroDef, Pin, Rect
from def_lef_viewer.parsers import parse_def, parse_lef

ROOT = Path(__file__).resolve().parent.parent


def test_sample_designs_metrics_and_checks() -> None:
    macros = parse_lef(ROOT / "LEF_2MACRO1 1.txt")
    d_sq = parse_def(ROOT / "DEF_MACRO1.txt")
    rep_sq = analyze_floorplan(d_sq, macros)
    assert rep_sq.metrics.macro_count == 6
    assert rep_sq.metrics.stdcell_count == 0
    assert rep_sq.metrics.unplaced_count == 1
    assert rep_sq.metrics.fixed_count == 4
    assert rep_sq.metrics.placed_count == 1
    assert rep_sq.metrics.die_area_mm2 > 0
    assert any(i.code == "UNPLACED_COMP" for i in rep_sq.issues)
    assert rep_sq.error_count == 0

    d_l = parse_def(ROOT / "Def_L 1.txt")
    rep_l = analyze_floorplan(d_l, macros)
    assert rep_l.error_count == 0
    assert rep_l.metrics.pins_by_side["top"] == 4


def test_detects_overlap_halo_blockage_out_of_die_and_stdcells() -> None:
    macros = {
        "M": MacroDef(name="M", width_um=100.0, height_um=40.0, macro_class="BLOCK"),
        "INV": MacroDef(name="INV", width_um=2.0, height_um=2.0, macro_class="CORE"),
    }
    d = DefData(
        design="qa_test",
        units=1000,
        die_polygon=[(0, 0), (0, 200000), (100000, 200000), (100000, 100000), (200000, 100000), (200000, 0)],
        components=[
            Component(inst="u0", cell="M", status="FIXED", x=0, y=0, orient="E", halo=(0, 0, 5000, 0)),
            Component(inst="u1", cell="M", status="PLACED", x=42000, y=0, orient="N"),
            Component(inst="u2", cell="M", status="PLACED", x=50000, y=10000, orient="N"),
            Component(inst="u3", cell="M", status="PLACED", x=110000, y=110000, orient="N"),
            Component(inst="u4", cell="MISSING_CELL", status="UNPLACED"),
            Component(inst="c0", cell="INV", status="PLACED", x=150000, y=10000, orient="N"),
        ],
        blockages=[
            Blockage(kind="PLACEMENT", rects=[Rect(145000, 5000, 160000, 20000)]),
        ],
        pins=[
            Pin(name="bad_pin", direction="INPUT", status="PLACED", x=150000, y=150000),
            Pin(name="unplaced_pin", direction="OUTPUT", status="UNPLACED"),
        ],
    )
    rep = analyze_floorplan(d, macros)
    codes = {iss.code for iss in rep.issues}
    assert {
        "OVERLAP",
        "HALO_VIOLATION",
        "BLOCKAGE_VIOLATION",
        "OUT_OF_DIE",
        "PIN_OUT_OF_DIE",
        "UNPLACED_COMP",
        "UNPLACED_PIN",
        "MISSING_LEF",
    } <= codes
    assert rep.metrics.macro_count == 5
    assert rep.metrics.stdcell_count == 1
    assert rep.metrics.stdcell_area_um2 == 4.0

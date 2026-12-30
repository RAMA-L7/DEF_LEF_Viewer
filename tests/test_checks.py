"""Unit tests for automated floorplan QA checks and metrics."""

import json
import random
from pathlib import Path

from def_lef_viewer.checks import floorplan as floorplan_mod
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


def test_stdcell_overlap_summarized_for_stacked_core_cells() -> None:
    macros = {
        "INV": MacroDef(name="INV", width_um=2.0, height_um=2.0, macro_class="CORE"),
    }
    components = [
        Component(inst=f"c{i:02d}", cell="INV", status="PLACED", x=1000, y=1000, orient="N")
        for i in range(30)
    ]
    d = DefData(
        design="stacked_stdcells",
        units=1000,
        die_polygon=[(0, 0), (0, 20000), (20000, 20000), (20000, 0)],
        components=components,
    )
    rep = analyze_floorplan(d, macros)
    std_issues = [i for i in rep.issues if i.code == "STDCELL_OVERLAP"]
    assert len(std_issues) == 1
    iss = std_issues[0]
    assert iss.severity == "WARNING"
    assert "435" in iss.message
    assert len(iss.rects) <= 5
    assert len(iss.rects) == 5
    assert iss.rect == iss.rects[0]
    assert rep.error_count == 0
    assert rep.warning_count == 1


def test_stdcell_overlap_individual_when_at_or_below_threshold() -> None:
    macros = {
        "INV": MacroDef(name="INV", width_um=2.0, height_um=2.0, macro_class="CORE"),
    }
    d = DefData(
        design="few_stdcells",
        units=1000,
        die_polygon=[(0, 0), (0, 20000), (20000, 20000), (20000, 0)],
        components=[
            Component(inst="z_cell", cell="INV", status="PLACED", x=1000, y=1000, orient="N"),
            Component(inst="a_cell", cell="INV", status="PLACED", x=1500, y=1000, orient="N"),
        ],
    )
    rep = analyze_floorplan(d, macros)
    std_issues = [i for i in rep.issues if i.code == "STDCELL_OVERLAP"]
    assert len(std_issues) == 1
    assert std_issues[0].severity == "WARNING"
    assert std_issues[0].entities == ("a_cell", "z_cell")
    assert std_issues[0].rect is not None
    assert len(std_issues[0].rects) == 1


def test_macro_to_macro_overlap_remains_individual_error() -> None:
    macros = {
        "M": MacroDef(name="M", width_um=10.0, height_um=10.0, macro_class="BLOCK"),
    }
    d = DefData(
        design="macro_overlap",
        units=1000,
        die_polygon=[(0, 0), (0, 50000), (50000, 50000), (50000, 0)],
        components=[
            Component(inst="m2", cell="M", status="PLACED", x=0, y=0, orient="N"),
            Component(inst="m0", cell="M", status="PLACED", x=5000, y=0, orient="N"),
            Component(inst="m1", cell="M", status="PLACED", x=8000, y=0, orient="N"),
        ],
    )
    rep = analyze_floorplan(d, macros)
    ov_issues = [i for i in rep.issues if i.code == "OVERLAP"]
    assert len(ov_issues) == 3
    assert all(i.severity == "ERROR" for i in ov_issues)
    assert [i.entities for i in ov_issues] == [
        ("m0", "m1"),
        ("m0", "m2"),
        ("m1", "m2"),
    ]


def test_macro_vs_stdcell_overlap_summarized_when_excessive() -> None:
    macros = {
        "M": MacroDef(name="M", width_um=20.0, height_um=20.0, macro_class="BLOCK"),
        "INV": MacroDef(name="INV", width_um=1.0, height_um=1.0, macro_class="CORE"),
    }
    components = [Component(inst="macro0", cell="M", status="FIXED", x=0, y=0, orient="N")]
    components.extend(
        Component(inst=f"c{i:02d}", cell="INV", status="PLACED", x=(i % 5) * 2000, y=(i // 5) * 2000, orient="N")
        for i in range(25)
    )
    d = DefData(
        design="macro_vs_stdcells",
        units=1000,
        die_polygon=[(0, 0), (0, 50000), (50000, 50000), (50000, 0)],
        components=components,
    )
    rep = analyze_floorplan(d, macros)
    ov_issues = [i for i in rep.issues if i.code == "OVERLAP"]
    assert len(ov_issues) == 1
    assert ov_issues[0].severity == "ERROR"
    assert "25" in ov_issues[0].message
    assert len(ov_issues[0].rects) == 5
    assert rep.error_count == 1
    assert rep.warning_count == 0


def test_analyze_floorplan_determinism_and_numpy_fallback(monkeypatch) -> None:
    macros = {
        "M": MacroDef(name="M", width_um=10.0, height_um=10.0, macro_class="BLOCK"),
        "INV": MacroDef(name="INV", width_um=2.0, height_um=2.0, macro_class="CORE"),
    }
    base_components = [
        Component(inst="u0", cell="M", status="FIXED", x=0, y=0, orient="N", halo=(0, 0, 2000, 0)),
        Component(inst="u1", cell="M", status="PLACED", x=11000, y=0, orient="N"),
        Component(inst="u2", cell="M", status="PLACED", x=5000, y=5000, orient="N"),
        Component(inst="u3", cell="MISSING", status="UNPLACED"),
        *[
            Component(inst=f"c{i:02d}", cell="INV", status="PLACED", x=30000, y=30000, orient="N")
            for i in range(25)
        ],
    ]
    blockages = [Blockage(kind="PLACEMENT", rects=[Rect(29000, 29000, 35000, 35000)])]
    pins = [
        Pin(name="p0", direction="INPUT", status="PLACED", x=50000, y=50000),
        Pin(name="p1", direction="OUTPUT", status="UNPLACED"),
    ]
    die = [(0, 0), (0, 40000), (40000, 40000), (40000, 0)]

    d1 = DefData(design="det", units=1000, die_polygon=die, components=list(base_components), blockages=blockages, pins=pins)
    s1 = json.dumps(analyze_floorplan(d1, macros).to_dict(), sort_keys=True)
    s2 = json.dumps(analyze_floorplan(d1, macros).to_dict(), sort_keys=True)
    assert s1 == s2

    rng = random.Random(42)
    shuffled = list(base_components)
    rng.shuffle(shuffled)
    d_shuf = DefData(design="det", units=1000, die_polygon=die, components=shuffled, blockages=blockages, pins=pins)
    s_shuf = json.dumps(analyze_floorplan(d_shuf, macros).to_dict(), sort_keys=True)
    assert s1 == s_shuf

    # Pure-Python fallback must produce byte-identical output to NumPy path
    monkeypatch.setattr(floorplan_mod, "np", None)
    s_fallback = json.dumps(analyze_floorplan(d_shuf, macros).to_dict(), sort_keys=True)
    assert s1 == s_fallback

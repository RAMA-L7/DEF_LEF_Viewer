"""Unit tests for the floorplan diff engine and OpenROAD/ISPD route guide parser."""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

from def_lef_viewer.diff import diff_floorplans
from def_lef_viewer.model import Component, DefData, MacroDef, Pin
from def_lef_viewer.parsers.guide_parser import parse_route_guide


def _sample_macros() -> dict[str, MacroDef]:
    return {
        "SRAM_10x20": MacroDef(name="SRAM_10x20", width_um=10.0, height_um=20.0, macro_class="BLOCK"),
        "INV_X1": MacroDef(name="INV_X1", width_um=1.0, height_um=2.0, macro_class="CORE"),
    }


def _make_base_def() -> DefData:
    return DefData(
        design="top_v1",
        units=1000,
        die_polygon=[(0, 0), (100_000, 100_000)],
        components=[
            Component(inst="u_mem_b", cell="SRAM_10x20", status="PLACED", x=10_000, y=10_000, orient="N"),
            Component(inst="u_mem_a", cell="SRAM_10x20", status="FIXED", x=50_000, y=20_000, orient="N"),
            Component(inst="u_mem_stay", cell="SRAM_10x20", status="FIXED", x=80_000, y=10_000, orient="N"),
            Component(inst="u_mem_removed", cell="SRAM_10x20", status="PLACED", x=80_000, y=60_000, orient="N"),
            Component(inst="c1", cell="INV_X1", status="PLACED", x=1_000, y=1_000, orient="N"),
            Component(inst="c2", cell="INV_X1", status="PLACED", x=2_000, y=1_000, orient="N"),
            Component(inst="c3", cell="INV_X1", status="PLACED", x=3_000, y=1_000, orient="N"),
        ],
        pins=[
            Pin(name="p_move", status="PLACED", x=0, y=10_000, orient="N"),
            Pin(name="p_stay", status="PLACED", x=0, y=20_000, orient="N"),
            Pin(name="p_removed", status="PLACED", x=0, y=30_000, orient="N"),
        ],
    )


def _make_after_def() -> DefData:
    return DefData(
        design="top_v2",
        units=1000,
        die_polygon=[(0, 0), (100_000, 100_000)],
        components=[
            # Macro moved (dx=+3 um, dy=+4 um, dist=5 um)
            Component(inst="u_mem_b", cell="SRAM_10x20", status="PLACED", x=13_000, y=14_000, orient="N"),
            # Macro orientation flip only
            Component(inst="u_mem_a", cell="SRAM_10x20", status="FIXED", x=50_000, y=20_000, orient="FN"),
            # Macro unchanged
            Component(inst="u_mem_stay", cell="SRAM_10x20", status="FIXED", x=80_000, y=10_000, orient="N"),
            # Added macros (two added -> net +1 macro over removed)
            Component(inst="u_mem_added_2", cell="SRAM_10x20", status="PLACED", x=20_000, y=60_000, orient="N"),
            Component(inst="u_mem_added_1", cell="SRAM_10x20", status="PLACED", x=40_000, y=60_000, orient="N"),
            # Stdcell moved (position)
            Component(inst="c1", cell="INV_X1", status="PLACED", x=1_500, y=1_000, orient="N"),
            # Stdcell moved (orient)
            Component(inst="c2", cell="INV_X1", status="PLACED", x=2_000, y=1_000, orient="FS"),
            # Stdcell unchanged
            Component(inst="c3", cell="INV_X1", status="PLACED", x=3_000, y=1_000, orient="N"),
            # Added stdcell
            Component(inst="c4", cell="INV_X1", status="PLACED", x=4_000, y=1_000, orient="N"),
        ],
        pins=[
            Pin(name="p_move", status="PLACED", x=0, y=15_000, orient="E"),
            Pin(name="p_stay", status="PLACED", x=0, y=20_000, orient="N"),
            Pin(name="p_added", status="PLACED", x=0, y=40_000, orient="N"),
        ],
    )


def test_diff_macros_pins_stdcells_and_utilization() -> None:
    macros = _sample_macros()
    diff = diff_floorplans(_make_base_def(), _make_after_def(), macros)

    assert [m.inst for m in diff.moved_macros] == ["u_mem_a", "u_mem_b"]

    flip = diff.moved_macros[0]
    assert flip.inst == "u_mem_a"
    assert flip.dx_um == 0.0
    assert flip.dy_um == 0.0
    assert flip.dist_um == 0.0
    assert flip.orient_changed is True
    assert flip.before_orient == "N"
    assert flip.after_orient == "FN"

    move = diff.moved_macros[1]
    assert move.inst == "u_mem_b"
    assert math.isclose(move.dx_um or 0.0, 3.0)
    assert math.isclose(move.dy_um or 0.0, 4.0)
    assert math.isclose(move.dist_um or 0.0, 5.0)
    assert move.orient_changed is False

    assert diff.added_components == ["c4", "u_mem_added_1", "u_mem_added_2"]
    assert diff.removed_components == ["u_mem_removed"]

    assert [p.name for p in diff.moved_pins] == ["p_move"]
    pm = diff.moved_pins[0]
    assert math.isclose(pm.dx_um or 0.0, 0.0)
    assert math.isclose(pm.dy_um or 0.0, 5.0)
    assert math.isclose(pm.dist_um or 0.0, 5.0)
    assert pm.orient_changed is True
    assert diff.added_pins == ["p_added"]
    assert diff.removed_pins == ["p_removed"]

    assert diff.stdcell_moved_count == 2
    # Die is 100x100 um = 10000 um2.
    # Macro: 200 um2 each -> +1 macro = +2.0%
    # Stdcell: 2 um2 each -> +1 stdcell = +0.02%
    assert math.isclose(diff.macro_utilization_delta_pct, 2.0)
    assert math.isclose(diff.stdcell_utilization_delta_pct, 0.02)


def test_diff_to_dict_is_deterministic_and_excludes_stdcell_moves() -> None:
    macros = _sample_macros()
    d1 = diff_floorplans(_make_base_def(), _make_after_def(), macros).to_dict()
    d2 = diff_floorplans(_make_base_def(), _make_after_def(), macros).to_dict()

    assert json.dumps(d1, sort_keys=True) == json.dumps(d2, sort_keys=True)
    assert d1["stdcell_moved_count"] == 2
    assert d1["summary"]["stdcell_moved_count"] == 2
    assert [m["inst"] for m in d1["moved_macros"]] == ["u_mem_a", "u_mem_b"]
    # Stdcells must never be expanded inside moved_macros
    assert all(not m["inst"].startswith("c") for m in d1["moved_macros"])


def test_diff_with_separate_after_macros() -> None:
    before_macros = {"BLK": MacroDef(name="BLK", width_um=10.0, height_um=10.0, macro_class="BLOCK")}
    after_macros = {"BLK": MacroDef(name="BLK", width_um=20.0, height_um=10.0, macro_class="BLOCK")}
    b_def = DefData(
        design="b",
        units=1000,
        die_polygon=[(0, 0), (100_000, 100_000)],
        components=[Component(inst="m0", cell="BLK", status="FIXED", x=0, y=0, orient="N")],
    )
    a_def = DefData(
        design="a",
        units=1000,
        die_polygon=[(0, 0), (100_000, 100_000)],
        components=[Component(inst="m0", cell="BLK", status="FIXED", x=0, y=0, orient="N")],
    )
    diff = diff_floorplans(b_def, a_def, before_macros, after_macros)
    assert diff.moved_macros == []
    assert math.isclose(diff.macro_utilization_delta_pct, 1.0)


def test_parse_route_guide_plain_and_gz(tmp_path: Path) -> None:
    guide_text = """# sample OpenROAD guide
net_a
(
0 0 50 50 Metal1
0 0 100 50 Metal2
)
net_b
(
50 50 100 100 Metal3
)
net_c
(
0 50 50 100 Metal2
)
"""
    plain = tmp_path / "sample.guide"
    plain.write_text(guide_text, encoding="utf-8")

    gz_path = tmp_path / "sample.guide.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as f:
        f.write(guide_text)

    res_plain = parse_route_guide(plain, nx=2, ny=2)
    res_gz = parse_route_guide(gz_path, bounds=(0, 0, 100, 100), nx=2, ny=2)

    assert res_plain == res_gz
    assert res_plain["nx"] == 2
    assert res_plain["ny"] == 2
    assert res_plain["bounds"] == [0.0, 0.0, 100.0, 100.0]
    assert res_plain["net_count"] == 3
    assert res_plain["rect_count"] == 4
    assert res_plain["layers"] == ["Metal1", "Metal2", "Metal3"]
    # Bottom row (y in [0, 50]): (0,0)-(50,50) hit by net_a M1 + M2 = 2; (50,0)-(100,50) hit by net_a M2 = 1
    # Top row (y in [50, 100]): (0,50)-(50,100) hit by net_c M2 = 1; (50,50)-(100,100) hit by net_b M3 = 1
    assert res_plain["counts"] == [[2, 1], [1, 1]]
    assert res_plain["max_count"] == 2


def test_parse_route_guide_max_nets_and_empty(tmp_path: Path) -> None:
    guide_text = """n1
(
0 0 10 10 M1
)
n2
(
10 10 20 20 M2
)
"""
    p = tmp_path / "limit.guide"
    p.write_text(guide_text, encoding="utf-8")

    limited = parse_route_guide(p, nx=2, ny=2, max_nets=1)
    assert limited["net_count"] == 1
    assert limited["rect_count"] == 1
    assert limited["layers"] == ["M1"]
    assert limited["max_count"] == 1

    empty = tmp_path / "empty.guide"
    empty.write_text("# only comment\n", encoding="utf-8")
    res_empty = parse_route_guide(empty, nx=4, ny=4)
    assert res_empty["bounds"] is None
    assert res_empty["net_count"] == 0
    assert res_empty["rect_count"] == 0
    assert res_empty["max_count"] == 0
    assert res_empty["layers"] == []
    assert len(res_empty["counts"]) == 4
    assert all(len(row) == 4 and all(v == 0 for v in row) for row in res_empty["counts"])

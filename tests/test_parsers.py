"""Unit tests for streaming DEF/LEF parsers (.gz, multi-LEF, polygons, multi-PORT, multi-hop SPECIALNETS)."""

import gzip
from pathlib import Path

from def_lef_viewer.parsers import parse_def, parse_lef, parse_lef_files, parse_lef_library

ROOT = Path(__file__).resolve().parent.parent


def test_parse_sample_lef() -> None:
    macros = parse_lef(ROOT / "LEF_2MACRO1 1.txt")
    assert set(macros) == {
        "TSDN28HPCPUHDB4096X33M4MWA",
        "TS1N28HPCPUHDHVTB2048X129M4SWBSO",
    }
    m1 = macros["TSDN28HPCPUHDB4096X33M4MWA"]
    assert m1.macro_class == "BLOCK"
    assert (m1.width_um, m1.height_um) == (373.995, 97.29)
    assert "AA[0]" in m1.pins
    assert m1.pins["AA[0]"].direction == "INPUT"
    assert len(m1.pins["AA[0]"].rects) == 3


def test_parse_sample_defs() -> None:
    d_sq = parse_def(ROOT / "DEF_MACRO1.txt")
    assert d_sq.design == "rp_top_top"
    assert d_sq.units == 2000
    assert len(d_sq.die_polygon) == 4
    assert len(d_sq.components) == 6
    assert d_sq.components[0].status == "UNPLACED"
    assert d_sq.components[1].orient == "S"
    assert d_sq.components[1].halo == (350, 0, 280, 0)
    assert len(d_sq.pins) > 40
    assert d_sq.pins[0].layer_rects[0].layer == "M4"

    d_l = parse_def(ROOT / "Def_L 1.txt")
    assert len(d_l.die_polygon) == 6
    assert len(d_l.components) == 6
    assert len(d_l.pins) == 15


def test_parse_edge_cases_gzip_polygons_and_multi_lef(tmp_path: Path) -> None:
    lef1 = tmp_path / "tech_macro1.lef"
    lef1.write_text(
        """
        MACRO CELL_A
          CLASS CORE ;
          ORIGIN -1.0 -2.0 ;
          SIZE 10.5 BY 20.25 ;
          OBS
            LAYER M1 ;
              RECT 0.0 0.0 10.5 20.25 ;
              POLYGON 0.0 0.0 5.0 0.0 5.0 5.0 ;
          END
        END CELL_A
        """,
        encoding="utf-8",
    )
    lef2_gz = tmp_path / "macro2.lef.gz"
    with gzip.open(lef2_gz, "wt", encoding="utf-8") as gz:
        gz.write(
            """
            # Comment header
            MACRO CELL_B
              CLASS PAD ;
              SIZE 50 BY 30 ;
              PIN P0
                DIRECTION INOUT ;
                PORT
                  LAYER M3 ;
                    RECT 1.0 2.0 3.0 4.0 ;
                    POLYGON 0.0 0.0 2.0 0.0 2.0 2.0 ;
                END
              END P0
            END CELL_B
            """
        )

    macros = parse_lef_files([lef1, lef2_gz])
    assert macros["CELL_A"].macro_class == "CORE"
    assert macros["CELL_A"].origin_um == (-1.0, -2.0)
    assert len(macros["CELL_A"].obs) == 1
    assert len(macros["CELL_A"].obs_polygons) == 1
    assert macros["CELL_B"].macro_class == "PAD"
    assert macros["CELL_B"].pins["P0"].direction == "INOUT"
    assert len(macros["CELL_B"].pins["P0"].polygons) == 1

    def_gz = tmp_path / "edge.def.gz"
    with gzip.open(def_gz, "wt", encoding="utf-8") as gz:
        gz.write(
            """
            VERSION 5.8 ; # version comment
            DESIGN edge_chip ;
            UNITS DISTANCE MICRONS 1000 ;
            DIEAREA ( -10000 -10000 ) ( 100000 100000 ) ;
            ROW R0 core_site -5000 -5000 N DO 10 BY 1 STEP 2000 0 ;
            COMPONENTS 2 ;
            - u_a CELL_A + PLACED ( -5000 -5000 ) FE + HALO SOFT 100 200 300 400 ;
            - u_b CELL_B + FIXED ( 20000 20000 ) N ;
            END COMPONENTS
            PINS 1 ;
            - p_in + NET n1 + DIRECTION INPUT # inline comment
              + PORT
                + LAYER M2 ( -50 0 ) ( 50 500 )
                + PLACED ( -10000 5000 ) W
              + PORT
                + LAYER M3 ( -50 0 ) ( 50 500 )
                + PLACED ( -10000 9000 ) W ;
            END PINS
            BLOCKAGES 2 ;
            - PLACEMENT + SOFT POLYGON ( 0 0 ) ( 1000 0 ) ( 1000 1000 ) ;
            - ROUTING M4 RECT ( 2000 2000 ) ( 4000 4000 ) ;
            END BLOCKAGES
            REGIONS 1 ;
            - reg_pd ( 0 0 ) ( 50000 50000 ) + TYPE FENCE ;
            END REGIONS
            GROUPS 1 ;
            - grp1 u_* + REGION reg_pd ;
            END GROUPS
            NETS 1 ;
            - n1 ( PIN p_in ) ( u_b P0 ) ;
            END NETS
            SPECIALNETS 1 ;
            - VDD ( * VDD ) + USE POWER + ROUTED M5 500 ( 0 10000 ) ( 50000 * ) ( * 30000 ) ;
            END SPECIALNETS
            END DESIGN
            """
        )

    d = parse_def(def_gz)
    assert d.design == "edge_chip"
    assert d.die_polygon == [(-10000, -10000), (100000, 100000)]
    assert d.components[0].x == -5000
    assert d.components[0].orient == "FE"
    assert d.components[0].halo == (100, 200, 300, 400)
    assert d.components[0].halo_soft is True
    assert d.pins[0].x == -10000 and len(d.pins[0].extra_ports) == 1
    assert len(d.pins[0].layer_rects) == 2
    assert len(d.rows) == 1
    assert len(d.blockages) == 2 and len(d.blockages[0].polygons) == 1
    assert len(d.regions) == 1 and d.regions[0].region_type == "FENCE"
    assert len(d.groups) == 1 and d.groups[0].region == "reg_pd"
    assert len(d.nets) == 1 and len(d.nets[0].connections) == 2
    # Two segments in (0,10000)->(50000,10000)->(50000,30000)
    assert len(d.specialnets) == 1 and len(d.specialnets[0].shapes) == 2


def test_parse_advanced_def_sections_and_routing(tmp_path: Path) -> None:
    def_file = tmp_path / "adv.def"
    def_file.write_text(
        """
        VERSION 5.8 ;
        DESIGN adv_chip ;
        UNITS DISTANCE MICRONS 1000 ;
        DIEAREA ( 0 0 ) ( 200000 200000 ) ;
        TRACKS X 100 DO 50 STEP 400 LAYER M2 M4 ;
        TRACKS Y 200 DO 40 STEP 500 LAYER M3 ;
        GCELLGRID X 0 DO 10 STEP 20000 ;
        GCELLGRID Y 0 DO 10 STEP 20000 ;
        VIAS 3 ;
        - VIA12
          + RECT M1 ( -50 -50 ) ( 50 50 )
          + RECT VIA1 ( -25 -25 ) ( 25 25 )
          + RECT M2 ( -60 -40 ) ( 60 40 ) ;
        - VIA23_RULE
          + VIARULE VR_23
          + CUTSIZE 100 100
          + LAYERS M2 VIA2 M3
          + CUTSPACING 120 120
          + ENCLOSURE 30 30 30 30
          + PATTERN 1_0 ;
        - VIA34_MASK
          + RECT M3 + MASK 1 ( -40 -40 ) ( 40 40 )
          + RECT M4 ( -40 -40 ) ( 40 40 )
          + PATTERNNAME PAT_A ;
        END VIAS
        NONDEFAULTRULES 2 ;
        - 2W2S
          + HARDSPACING
          + LAYER M2 WIDTH 200 SPACING 200
          + VIA VIA12 ;
        - CLK_NDR
          + LAYER M4 WIDTH 400 SPACING 300 ;
        END NONDEFAULTRULES
        NETS 2 ;
        - sig_bus ( PIN p_a ) ( u1 A )
          + ROUTED M2 ( 1000 2000 ) ( 5000 * ) VIA23 ( * 8000 )
            NEW M3 ( 5000 8000 50 ) ( 9000 * ) VIA34_MASK N ;
        - sig_fix ( u1 Y ) ( PIN p_b )
          + FIXED M4 ( 10000 10000 ) ( 10000 20000 ) ;
        END NETS
        SPECIALNETS 2 ;
        - VDD ( * VDD ) + USE POWER
          + RECT M5 ( 0 0 ) ( 1000 5000 )
          + ROUTED M5 800 + SHAPE STRIPE ( 10000 0 ) ( 10000 200000 ) VIA56
            NEW M6 1200 + SHAPE RING ( 0 10000 ) ( 200000 * ) ( * 190000 ) ;
        - VSS ( * VSS ) + USE GROUND
          + ROUTED M1 200 + SHAPE FOLLOWPIN ( 0 2000 ) ( 200000 * ) ;
        END SPECIALNETS
        END DESIGN
        """,
        encoding="utf-8",
    )

    d = parse_def(def_file)
    assert len(d.tracks) == 2
    assert d.tracks[0].direction == "X"
    assert (d.tracks[0].start, d.tracks[0].num_tracks, d.tracks[0].step) == (100, 50, 400)
    assert d.tracks[0].layers == ("M2", "M4")
    assert d.tracks[1].direction == "Y"
    assert d.tracks[1].layers == ("M3",)

    assert len(d.gcell_grids) == 2
    assert d.gcell_grids[0].direction == "X"
    assert (d.gcell_grids[0].start, d.gcell_grids[0].num_cells, d.gcell_grids[0].step) == (0, 10, 20000)
    assert d.gcell_grids[1].direction == "Y"

    assert set(d.vias) == {"VIA12", "VIA23_RULE", "VIA34_MASK"}
    assert len(d.vias["VIA12"].layers) == 3
    assert [lr.layer for lr in d.vias["VIA12"].layers] == ["M1", "VIA1", "M2"]
    assert d.vias["VIA23_RULE"].layers == ()
    assert len(d.vias["VIA34_MASK"].layers) == 2

    assert d.ndr_names == ["2W2S", "CLK_NDR"]

    sig_bus = d.nets[0]
    assert sig_bus.name == "sig_bus"
    assert len(sig_bus.connections) == 2
    # M2: (1000,2000)->(5000,2000)->(5000,8000); M3: (5000,8000)->(9000,8000)
    assert len(sig_bus.shapes) == 3
    assert [s.layer for s in sig_bus.shapes] == ["M2", "M2", "M3"]
    assert sig_bus.vias == [("VIA23", 5000, 2000), ("VIA34_MASK", 9000, 8000)]

    sig_fix = d.nets[1]
    assert len(sig_fix.shapes) == 1
    assert sig_fix.shapes[0].layer == "M4"
    assert sig_fix.vias == []

    vdd = d.specialnets[0]
    assert vdd.use == "POWER"
    # 1 +RECT + 1 STRIPE segment + 2 RING segments = 4 shapes
    assert len(vdd.shapes) == 4
    assert vdd.shapes[0].layer == "M5"
    assert (vdd.shapes[0].rect.x0, vdd.shapes[0].rect.y0, vdd.shapes[0].rect.x1, vdd.shapes[0].rect.y1) == (
        0,
        0,
        1000,
        5000,
    )
    assert vdd.vias == [("VIA56", 10000, 200000)]

    vss = d.specialnets[1]
    assert vss.use == "GROUND"
    assert len(vss.shapes) == 1
    assert vss.shapes[0].layer == "M1"


def test_parse_lef_library_sites_layers_and_macros(tmp_path: Path) -> None:
    tech_lef = tmp_path / "tech.lef"
    tech_lef.write_text(
        """
        SITE core
          CLASS CORE ;
          SIZE 0.46 BY 1.40 ;
        END core

        SITE io_site
          CLASS PAD ;
          SIZE 20.0 BY 100.0 ;
        END io_site

        LAYER M1
          TYPE ROUTING ;
          DIRECTION HORIZONTAL ;
          PITCH 0.14 ;
          WIDTH 0.07 ;
        END M1

        LAYER M2
          TYPE ROUTING ;
          DIRECTION VERTICAL ;
          PITCH 0.20 0.24 ;
          WIDTH 0.10 ;
        END M2

        LAYER VIA1
          TYPE CUT ;
        END VIA1
        """,
        encoding="utf-8",
    )
    macro_lef = tmp_path / "cells.lef"
    macro_lef.write_text(
        """
        MACRO INV_X1
          CLASS CORE ;
          SIZE 0.92 BY 1.40 ;
          PIN A
            DIRECTION INPUT ;
            PORT
              LAYER M1 ;
                RECT 0.1 0.2 0.3 0.4 ;
            END
          END A
        END INV_X1
        """,
        encoding="utf-8",
    )

    lib = parse_lef_library([tech_lef, macro_lef])
    assert set(lib.sites) == {"core", "io_site"}
    assert lib.sites["core"].site_class == "CORE"
    assert (lib.sites["core"].width_um, lib.sites["core"].height_um) == (0.46, 1.40)
    assert lib.sites["io_site"].site_class == "PAD"

    assert set(lib.layers) == {"M1", "M2", "VIA1"}
    assert lib.layers["M1"].layer_type == "ROUTING"
    assert lib.layers["M1"].direction == "HORIZONTAL"
    assert lib.layers["M1"].pitch_um == 0.14
    assert lib.layers["M1"].width_um == 0.07
    assert lib.layers["M2"].direction == "VERTICAL"
    assert lib.layers["M2"].pitch_um == 0.20
    assert lib.layers["VIA1"].layer_type == "CUT"
    assert lib.layers["VIA1"].direction is None

    assert set(lib.macros) == {"INV_X1"}
    assert lib.macros["INV_X1"].macro_class == "CORE"

    # Single-path call also works
    lib_single = parse_lef_library(tech_lef)
    assert set(lib_single.sites) == {"core", "io_site"}

    # Backward compatibility of parse_lef and parse_lef_files
    assert set(parse_lef(macro_lef)) == {"INV_X1"}
    assert set(parse_lef_files([tech_lef, macro_lef])) == {"INV_X1"}

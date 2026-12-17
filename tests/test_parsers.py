"""Unit tests for streaming DEF/LEF parsers (.gz, multi-LEF, polygons, multi-PORT, multi-hop SPECIALNETS)."""

import gzip
from pathlib import Path

from def_lef_viewer.parsers import parse_def, parse_lef, parse_lef_files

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

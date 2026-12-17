"""Unit tests for orientation transforms, LEF ORIGIN, and rectilinear polygon geometry."""

from def_lef_viewer.model import (
    Component,
    MacroDef,
    Rect,
    component_bbox,
    nearest_die_edge,
    point_in_polygon,
    polygon_area,
    rect_in_polygon,
    transform_box_point,
    transform_box_polygon,
    transform_box_rect,
    transform_local_rect,
)


def test_orientation_swaps_and_pin1_corners() -> None:
    macro = MacroDef(name="MEM", width_um=100.0, height_um=40.0)
    macros = {"MEM": macro}

    c_n = Component(inst="u0", cell="MEM", status="PLACED", x=1000, y=2000, orient="N")
    assert component_bbox(c_n, macros, 1000) == Rect(1000, 2000, 101000, 42000)

    c_e = Component(inst="u1", cell="MEM", status="PLACED", x=1000, y=2000, orient="E")
    assert component_bbox(c_e, macros, 1000) == Rect(1000, 2000, 41000, 102000)

    c_fw = Component(inst="u2", cell="MEM", status="FIXED", x=0, y=0, orient="FW")
    assert component_bbox(c_fw, macros, 1000) == Rect(0, 0, 40000, 100000)

    assert transform_box_point(0, 0, 100, 40, 10, 20, "N") == (10, 20)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "FN") == (110, 20)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "S") == (110, 60)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "FS") == (10, 60)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "W") == (50, 20)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "E") == (10, 120)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "FE") == (10, 20)
    assert transform_box_point(0, 0, 100, 40, 10, 20, "FW") == (50, 120)


def test_lef_origin_and_polygon_transforms() -> None:
    # Macro SIZE 100x40 with ORIGIN (10, 5): local (-10, -5) maps to normalized (0, 0)
    assert transform_box_point(-10, -5, 100, 40, 1000, 2000, "N", origin_x=10, origin_y=5) == (1000, 2000)
    assert transform_box_point(-10, -5, 100, 40, 1000, 2000, "S", origin_x=10, origin_y=5) == (1100, 2040)

    r = Rect(0, 0, 10, 5)
    assert transform_box_rect(r, 100, 40, 0, 0, "E") == Rect(0, 90, 5, 100)
    assert transform_local_rect(Rect(0, 0, 10, 5), 50, 50, "S") == Rect(40, 45, 50, 50)

    poly = transform_box_polygon(((0, 0), (10, 0), (10, 5)), 100, 40, 0, 0, "N", origin_x=5, origin_y=2)
    assert poly == [(5, 2), (15, 2), (15, 7)]


def test_l_shape_polygon_area_containment_and_edges() -> None:
    l_poly = [(0, 0), (0, 200), (100, 200), (100, 100), (200, 100), (200, 0)]
    assert polygon_area(l_poly) == 30000.0

    assert point_in_polygon(50, 150, l_poly)
    assert point_in_polygon(150, 50, l_poly)
    assert not point_in_polygon(150, 150, l_poly)

    assert rect_in_polygon(Rect(110, 10, 190, 90), l_poly)
    assert not rect_in_polygon(Rect(50, 50, 150, 150), l_poly)
    u_poly = [(0, 0), (0, 100), (30, 100), (30, 30), (70, 30), (70, 100), (100, 100), (100, 0)]
    assert not rect_in_polygon(Rect(10, 50, 90, 80), u_poly)

    side, dist = nearest_die_edge((150, 99), l_poly)
    assert side == "top"
    assert dist == 1.0

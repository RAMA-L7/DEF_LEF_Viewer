"""Streaming IEEE DEF parser (.def and .def.gz) supporting halos, multi-port pins, blockages, rows, regions, groups, and nets."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Union

from def_lef_viewer.model import (
    Blockage,
    Component,
    DefData,
    GCellGrid,
    Group,
    LayerPolygon,
    LayerRect,
    Net,
    NetConnection,
    Pin,
    Rect,
    Region,
    Row,
    TrackGrid,
    ViaDef,
)
from def_lef_viewer.parsers.common import (
    DEF_RECT_RE,
    INT_PAIR_RE,
    collect_semicolon_statement,
    iter_clean_lines,
)

VERSION_RE = re.compile(r"^VERSION\s+(\S+)")
DESIGN_RE = re.compile(r"^DESIGN\s+(\S+)")
UNITS_RE = re.compile(r"UNITS\s+DISTANCE\s+MICRONS\s+(\d+)")
ROW_RE = re.compile(
    r"^ROW\s+(\S+)\s+(\S+)\s+(-?\d+)\s+(-?\d+)\s+([NSEWFR]{1,2})\s+"
    r"DO\s+(\d+)\s+BY\s+(\d+)\s+STEP\s+(-?\d+)\s+(-?\d+)",
    re.IGNORECASE,
)
TRACKS_RE = re.compile(
    r"^TRACKS\s+(X|Y)\s+(-?\d+)\s+DO\s+(\d+)\s+STEP\s+(\d+)(.*)$",
    re.IGNORECASE,
)
TRACKS_LAYER_RE = re.compile(r"\bLAYER\s+([^;]+)", re.IGNORECASE)
GCELLGRID_RE = re.compile(
    r"^GCELLGRID\s+(X|Y)\s+(-?\d+)\s+DO\s+(\d+)\s+STEP\s+(\d+)",
    re.IGNORECASE,
)
VIA_HEAD_RE = re.compile(r"^-\s+(\S+)\s*(.*);$", re.DOTALL)
VIA_RECT_RE = re.compile(
    r"\+\s+RECT\s+(\S+)(?:\s+\+\s+MASK\s+\d+)?\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)",
    re.IGNORECASE,
)
NDR_HEAD_RE = re.compile(r"^-\s+(\S+)")
COMP_HEAD_RE = re.compile(r"^-\s+(\S+)\s+(\S+)\s+(.*);$")
COMP_STATUS_RE = re.compile(
    r"\+\s+(UNPLACED|PLACED|FIXED|COVER)(?:\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+([NSEWFR]{1,2}))?"
)
HALO_RE = re.compile(
    r"\+\s+HALO(?:\s+(SOFT))?\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)"
)
PIN_HEAD_RE = re.compile(r"^-\s+(\S+)\s+(.*);$")
PIN_NET_RE = re.compile(r"\+\s+NET\s+(\S+)")
PIN_DIR_RE = re.compile(r"\+\s+DIRECTION\s+(INPUT|OUTPUT|INOUT|FEEDTHRU)")
PIN_USE_RE = re.compile(r"\+\s+USE\s+(\S+)")
PIN_LAYER_RE = re.compile(
    r"\+\s+LAYER\s+(\S+)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)"
)
PIN_POLYGON_RE = re.compile(r"\+\s+POLYGON\s+(\S+)((?:\s*\(\s*-?\d+\s+-?\d+\s*\))+)")
PIN_LOC_RE = re.compile(
    r"\+\s+(UNPLACED|PLACED|FIXED|COVER)(?:\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*([NSEWFR]{1,2})?)?"
)
BLOCKAGE_PLACEMENT_RE = re.compile(r"^-\s+PLACEMENT\b(.*)$")
BLOCKAGE_ROUTING_RE = re.compile(r"^-\s+ROUTING\s+(\S+)(.*)$")
BLOCKAGE_COMP_RE = re.compile(r"\+\s+COMPONENT\s+(\S+)")
BLOCKAGE_PARTIAL_RE = re.compile(r"\+\s+PARTIAL\s+([0-9]*\.?[0-9]+)")
BLOCKAGE_POLY_RE = re.compile(r"POLYGON\s+((?:\(\s*-?\d+\s+-?\d+\s*\)\s*)+)")
REGION_HEAD_RE = re.compile(r"^-\s+(\S+)\s+(.*);$")
REGION_TYPE_RE = re.compile(r"\+\s+TYPE\s+(FENCE|GUIDE)")
GROUP_HEAD_RE = re.compile(r"^-\s+(\S+)\s+(.*);$")
GROUP_REGION_RE = re.compile(r"\+\s+REGION\s+(\S+)")
NET_HEAD_RE = re.compile(r"^-\s+(\S+)\s+(.*);$")
NET_CONN_RE = re.compile(r"\(\s*(\S+)\s+(\S+)\s*\)")
NET_USE_RE = re.compile(r"\+\s+USE\s+(\S+)")
NET_CLAUSE_SPLIT_RE = re.compile(
    r"(?=\+\s+(?:ROUTED|FIXED|COVER|NOSHIELD|SHIELDNET|USE|RECT|POLYGON|NONDEFAULTRULE|SOURCE|WEIGHT|XTALK|ORIGINAL|PATTERN|ESTCAP|FIXEDBUMP|PROPERTY)\b)",
    re.IGNORECASE,
)
NET_CONN_SPLIT_RE = re.compile(
    r"\+\s+(?:ROUTED|FIXED|COVER|NOSHIELD|SHIELDNET|USE|RECT|POLYGON|NONDEFAULTRULE|SOURCE|WEIGHT|XTALK|ORIGINAL|PATTERN|ESTCAP|FIXEDBUMP|PROPERTY)\b",
    re.IGNORECASE,
)
NET_DIRECT_RECT_RE = re.compile(
    r"^\+\s+RECT\s+(\S+)(?:\s+\+\s+MASK\s+\d+)?\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)",
    re.IGNORECASE,
)
_ROUTE_SUB_KEYWORDS = frozenset(
    {
        "SHAPE",
        "MASK",
        "STYLE",
        "TAPER",
        "TAPERRULE",
        "VIRTUAL",
        "RECT",
        "DO",
        "BY",
        "STEP",
        "NEW",
        "+",
    }
)
_DEF_ORIENTS = frozenset({"N", "S", "E", "W", "FN", "FS", "FE", "FW"})


def _parse_component(stmt: str) -> Component | None:
    m = COMP_HEAD_RE.match(stmt)
    if not m:
        return None
    inst, cell, rest = m.groups()
    status = "UNPLACED"
    x = y = None
    orient = "N"
    sm = COMP_STATUS_RE.search(rest)
    if sm:
        status = sm.group(1).upper()
        if sm.group(2) is not None and sm.group(3) is not None:
            x, y = int(sm.group(2)), int(sm.group(3))
        if sm.group(4):
            orient = sm.group(4).upper()
    halo = None
    halo_soft = False
    hm = HALO_RE.search(rest)
    if hm:
        halo_soft = hm.group(1) is not None
        halo = (int(hm.group(2)), int(hm.group(3)), int(hm.group(4)), int(hm.group(5)))
    return Component(
        inst=inst,
        cell=cell,
        status=status,
        x=x,
        y=y,
        orient=orient,
        halo=halo,
        halo_soft=halo_soft,
    )


def _parse_pin(stmt: str) -> Pin | None:
    m = PIN_HEAD_RE.match(stmt)
    if not m:
        return None
    name, rest = m.groups()
    net_m = PIN_NET_RE.search(rest)
    dir_m = PIN_DIR_RE.search(rest)
    use_m = PIN_USE_RE.search(rest)

    # Split multi-PORT sections if present; port 0 becomes primary pin location
    port_chunks = re.split(r"\+\s+PORT\b", rest)
    all_layer_rects: list[LayerRect] = []
    all_layer_polys: list[LayerPolygon] = []
    extra_ports: list[tuple[int, int, str]] = []
    status = None
    x = y = None
    orient = "N"

    for idx, chunk in enumerate(port_chunks):
        for lm in PIN_LAYER_RE.finditer(chunk):
            all_layer_rects.append(
                LayerRect(
                    layer=lm.group(1),
                    rect=Rect(int(lm.group(2)), int(lm.group(3)), int(lm.group(4)), int(lm.group(5))),
                )
            )
        for pm in PIN_POLYGON_RE.finditer(chunk):
            pts = tuple((float(px), float(py)) for px, py in INT_PAIR_RE.findall(pm.group(2)))
            if len(pts) >= 3:
                all_layer_polys.append(LayerPolygon(layer=pm.group(1), points=pts))

        loc_m = PIN_LOC_RE.search(chunk)
        if loc_m:
            loc_status = loc_m.group(1).upper()
            lx = int(loc_m.group(2)) if loc_m.group(2) is not None else None
            ly = int(loc_m.group(3)) if loc_m.group(3) is not None else None
            lo = loc_m.group(4).upper() if loc_m.group(4) else "N"
            if status is None:
                status = loc_status
                x, y, orient = lx, ly, lo
            elif idx > 0 and lx is not None and ly is not None:
                extra_ports.append((lx, ly, lo))

    return Pin(
        name=name,
        net=net_m.group(1) if net_m else None,
        direction=dir_m.group(1).upper() if dir_m else None,
        use=use_m.group(1).upper() if use_m else None,
        status=status,
        x=x,
        y=y,
        orient=orient,
        layer_rects=all_layer_rects,
        layer_polygons=all_layer_polys,
        extra_ports=extra_ports,
    )


def _parse_blockage(stmt: str) -> Blockage | None:
    body = stmt.rstrip(";").strip()
    rects = [
        Rect(int(r.group(1)), int(r.group(2)), int(r.group(3)), int(r.group(4)))
        for r in DEF_RECT_RE.finditer(body)
    ]
    polygons = [
        tuple((float(px), float(py)) for px, py in INT_PAIR_RE.findall(pm.group(1)))
        for pm in BLOCKAGE_POLY_RE.finditer(body)
    ]
    pm = BLOCKAGE_PLACEMENT_RE.match(body)
    if pm:
        rest = pm.group(1)
        cm = BLOCKAGE_COMP_RE.search(rest)
        part_m = BLOCKAGE_PARTIAL_RE.search(rest)
        return Blockage(
            kind="PLACEMENT",
            rects=rects,
            polygons=polygons,
            component=cm.group(1) if cm else None,
            soft="+ SOFT" in rest,
            partial=float(part_m.group(1)) if part_m else None,
        )
    rm = BLOCKAGE_ROUTING_RE.match(body)
    if rm:
        return Blockage(kind="ROUTING", rects=rects, polygons=polygons, layer=rm.group(1))
    return None


def _parse_via(stmt: str) -> ViaDef | None:
    m = VIA_HEAD_RE.match(stmt)
    if not m:
        return None
    name, rest = m.groups()
    rects = tuple(
        LayerRect(
            layer=rm.group(1),
            rect=Rect(int(rm.group(2)), int(rm.group(3)), int(rm.group(4)), int(rm.group(5))),
        )
        for rm in VIA_RECT_RE.finditer(rest)
    )
    return ViaDef(name=name, layers=rects)


def _parse_routing_geometry(
    rest: str, is_special: bool
) -> tuple[list[LayerRect], list[tuple[str, int, int]]]:
    shapes: list[LayerRect] = []
    vias: list[tuple[str, int, int]] = []
    clauses = NET_CLAUSE_SPLIT_RE.split(rest)

    for clause in clauses:
        c = clause.strip()
        if not c.startswith("+"):
            continue

        direct_rect_m = NET_DIRECT_RECT_RE.match(c)
        if direct_rect_m:
            shapes.append(
                LayerRect(
                    layer=direct_rect_m.group(1),
                    rect=Rect(
                        int(direct_rect_m.group(2)),
                        int(direct_rect_m.group(3)),
                        int(direct_rect_m.group(4)),
                        int(direct_rect_m.group(5)),
                    ),
                )
            )
            continue

        head_m = re.match(r"^\+\s+(ROUTED|FIXED|COVER)\s+(.*)$", c, re.IGNORECASE | re.DOTALL)
        if not head_m:
            continue

        subpaths = re.split(r"\bNEW\b", head_m.group(2), flags=re.IGNORECASE)
        for sub in subpaths:
            normalized = sub.replace("(", " ( ").replace(")", " ) ")
            tokens = normalized.split()
            if not tokens:
                continue

            idx = 0
            layer = tokens[idx]
            idx += 1

            width = 0
            if is_special and idx < len(tokens) and tokens[idx].lstrip("-").isdigit():
                width = int(tokens[idx])
                idx += 1
            half = max(width * 0.5, 1.0)

            prev_x: int | None = None
            prev_y: int | None = None
            prev_was_point = False
            pts_in_sub: list[tuple[int, int]] = []

            while idx < len(tokens):
                tok = tokens[idx]
                upper = tok.upper()

                if tok == "+":
                    # Skip sub-clause modifiers like + SHAPE STRIPE, + MASK 1, + STYLE 2, + TAPER, + TAPERRULE rule
                    idx += 1
                    if idx < len(tokens):
                        mod = tokens[idx].upper()
                        idx += 1
                        if mod in ("SHAPE", "MASK", "STYLE", "TAPERRULE") and idx < len(tokens):
                            idx += 1
                    prev_was_point = False
                    continue

                if upper in ("VIRTUAL", "RECT"):
                    # Skip RECT ( dx1 dy1 dx2 dy2 ) or VIRTUAL keyword
                    idx += 1
                    if upper == "RECT" and idx < len(tokens) and tokens[idx] == "(":
                        while idx < len(tokens) and tokens[idx] != ")":
                            idx += 1
                        if idx < len(tokens):
                            idx += 1
                    continue

                if tok == "(":
                    # Parse coordinate tuple: ( x y [ext] )
                    if idx + 3 < len(tokens):
                        sx, sy = tokens[idx + 1], tokens[idx + 2]
                        close_idx = idx + 3
                        while close_idx < len(tokens) and tokens[close_idx] != ")":
                            close_idx += 1
                        if close_idx < len(tokens):
                            try:
                                cur_x = prev_x if sx == "*" else int(sx)
                                cur_y = prev_y if sy == "*" else int(sy)
                            except ValueError:
                                idx = close_idx + 1
                                prev_was_point = False
                                continue
                            if cur_x is not None and cur_y is not None:
                                if prev_x is not None and prev_y is not None:
                                    if (
                                        is_special
                                        and width == 0
                                        and prev_x != cur_x
                                        and prev_y != cur_y
                                    ):
                                        shapes.append(
                                            LayerRect(
                                                layer=layer,
                                                rect=Rect(
                                                    min(prev_x, cur_x),
                                                    min(prev_y, cur_y),
                                                    max(prev_x, cur_x),
                                                    max(prev_y, cur_y),
                                                ),
                                            )
                                        )
                                    else:
                                        shapes.append(
                                            LayerRect(
                                                layer=layer,
                                                rect=Rect(
                                                    min(prev_x, cur_x) - half,
                                                    min(prev_y, cur_y) - half,
                                                    max(prev_x, cur_x) + half,
                                                    max(prev_y, cur_y) + half,
                                                ),
                                            )
                                        )
                                prev_x, prev_y = cur_x, cur_y
                                pts_in_sub.append((cur_x, cur_y))
                                prev_was_point = True
                            idx = close_idx + 1
                            continue
                    idx += 1
                    prev_was_point = False
                    continue

                if prev_was_point and upper not in _ROUTE_SUB_KEYWORDS and prev_x is not None and prev_y is not None:
                    vias.append((tok, prev_x, prev_y))
                    idx += 1
                    if idx < len(tokens) and tokens[idx].upper() in _DEF_ORIENTS:
                        idx += 1
                    # Skip optional DO ... BY ... STEP ... after via array
                    if idx < len(tokens) and tokens[idx].upper() == "DO":
                        while idx < len(tokens) and tokens[idx] != "(" and tokens[idx] != "+":
                            idx += 1
                    prev_was_point = False
                    continue

                idx += 1
                prev_was_point = False

    return shapes, vias


def _parse_net(stmt: str, is_special: bool) -> Net | None:
    m = NET_HEAD_RE.match(stmt)
    if not m:
        return None
    name, rest = m.groups()
    conn_section = NET_CONN_SPLIT_RE.split(rest, maxsplit=1)[0]
    conns = [NetConnection(target=cm.group(1), pin=cm.group(2)) for cm in NET_CONN_RE.finditer(conn_section)]
    use_m = NET_USE_RE.search(rest)
    shapes, vias = _parse_routing_geometry(rest, is_special=is_special)
    return Net(
        name=name,
        connections=conns,
        is_special=is_special,
        use=use_m.group(1).upper() if use_m else None,
        shapes=shapes,
        vias=vias,
    )


def parse_def(path: Union[str, Path]) -> DefData:
    """Stream-parse a plain or .gz IEEE DEF file into a DefData model."""
    d = DefData()
    line_iter = iter_clean_lines(path)

    for ln in line_iter:
        if ln.startswith("PROPERTYDEFINITIONS"):
            for inner in line_iter:
                if inner.startswith("END PROPERTYDEFINITIONS"):
                    break
            continue
        vm = VERSION_RE.match(ln)
        if vm:
            d.version = vm.group(1).rstrip(";")
        dm = DESIGN_RE.match(ln)
        if dm:
            d.design = dm.group(1).rstrip(";")
        um = UNITS_RE.search(ln)
        if um:
            d.units = int(um.group(1))
        if ln.startswith("DIEAREA"):
            stmt = collect_semicolon_statement(ln, line_iter)
            d.die_polygon = [(int(x), int(y)) for x, y in INT_PAIR_RE.findall(stmt)]
        elif ln.startswith("ROW "):
            stmt = collect_semicolon_statement(ln, line_iter)
            rm = ROW_RE.match(stmt)
            if rm:
                d.rows.append(
                    Row(
                        name=rm.group(1),
                        site=rm.group(2),
                        x=int(rm.group(3)),
                        y=int(rm.group(4)),
                        orient=rm.group(5).upper(),
                        num_x=int(rm.group(6)),
                        num_y=int(rm.group(7)),
                        step_x=int(rm.group(8)),
                        step_y=int(rm.group(9)),
                    )
                )
        elif ln.startswith("TRACKS "):
            stmt = collect_semicolon_statement(ln, line_iter)
            tm = TRACKS_RE.match(stmt.rstrip(";").strip())
            if tm:
                lm = TRACKS_LAYER_RE.search(tm.group(5))
                layers = tuple(lm.group(1).split()) if lm else ()
                d.tracks.append(
                    TrackGrid(
                        direction=tm.group(1).upper(),
                        start=int(tm.group(2)),
                        num_tracks=int(tm.group(3)),
                        step=int(tm.group(4)),
                        layers=layers,
                    )
                )
        elif ln.startswith("GCELLGRID "):
            stmt = collect_semicolon_statement(ln, line_iter)
            gm = GCELLGRID_RE.match(stmt.rstrip(";").strip())
            if gm:
                d.gcell_grids.append(
                    GCellGrid(
                        direction=gm.group(1).upper(),
                        start=int(gm.group(2)),
                        num_cells=int(gm.group(3)),
                        step=int(gm.group(4)),
                    )
                )
        elif ln.startswith("VIAS "):
            for inner in line_iter:
                if inner.startswith("END VIAS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    via = _parse_via(stmt)
                    if via:
                        d.vias[via.name] = via
        elif ln.startswith("NONDEFAULTRULES "):
            for inner in line_iter:
                if inner.startswith("END NONDEFAULTRULES"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    nm = NDR_HEAD_RE.match(stmt)
                    if nm:
                        d.ndr_names.append(nm.group(1))
        elif ln.startswith("COMPONENTS"):
            for inner in line_iter:
                if inner.startswith("END COMPONENTS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    comp = _parse_component(stmt)
                    if comp:
                        d.components.append(comp)
        elif ln.startswith("PINS"):
            for inner in line_iter:
                if inner.startswith("END PINS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    pin = _parse_pin(stmt)
                    if pin:
                        d.pins.append(pin)
        elif ln.startswith("BLOCKAGES"):
            for inner in line_iter:
                if inner.startswith("END BLOCKAGES"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    blk = _parse_blockage(stmt)
                    if blk:
                        d.blockages.append(blk)
        elif ln.startswith("REGIONS"):
            for inner in line_iter:
                if inner.startswith("END REGIONS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    rm = REGION_HEAD_RE.match(stmt)
                    if rm:
                        rname, rest = rm.groups()
                        tm = REGION_TYPE_RE.search(rest)
                        pairs = [(int(x), int(y)) for x, y in INT_PAIR_RE.findall(rest)]
                        rects = [
                            Rect(pairs[k][0], pairs[k][1], pairs[k + 1][0], pairs[k + 1][1])
                            for k in range(0, len(pairs) - 1, 2)
                        ]
                        d.regions.append(
                            Region(name=rname, region_type=tm.group(1) if tm else None, rects=rects)
                        )
        elif ln.startswith("GROUPS"):
            for inner in line_iter:
                if inner.startswith("END GROUPS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    gm = GROUP_HEAD_RE.match(stmt)
                    if gm:
                        gname, rest = gm.groups()
                        reg_m = GROUP_REGION_RE.search(rest)
                        pat_part = rest.split("+", 1)[0]
                        d.groups.append(
                            Group(
                                name=gname,
                                patterns=pat_part.split(),
                                region=reg_m.group(1) if reg_m else None,
                            )
                        )
        elif ln.startswith("SPECIALNETS"):
            for inner in line_iter:
                if inner.startswith("END SPECIALNETS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    net = _parse_net(stmt, is_special=True)
                    if net:
                        d.specialnets.append(net)
        elif ln.startswith("NETS"):
            for inner in line_iter:
                if inner.startswith("END NETS"):
                    break
                if inner.startswith("-"):
                    stmt = collect_semicolon_statement(inner, line_iter)
                    net = _parse_net(stmt, is_special=False)
                    if net:
                        d.nets.append(net)

    return d

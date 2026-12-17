"""Streaming IEEE DEF parser (.def and .def.gz) supporting halos, multi-port pins, blockages, rows, regions, groups, and nets."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Union

from def_lef_viewer.model import (
    Blockage,
    Component,
    DefData,
    Group,
    LayerPolygon,
    LayerRect,
    Net,
    NetConnection,
    Pin,
    Rect,
    Region,
    Row,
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
SPECIAL_ROUTED_HEAD_RE = re.compile(
    r"(?:ROUTED|NEW|FIXED|COVER)\s+(\S+)\s+(\d+)(?:\s+\+\s+SHAPE\s+\S+)?((?:\s*\(\s*(?:-?\d+|\*)\s+(?:-?\d+|\*)\s*\))+)"
)
SPECIAL_RECT_RE = re.compile(
    r"(?:ROUTED|NEW|FIXED|COVER)\s+(\S+)\s+\+\s+SHAPE\s+\S+\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)"
)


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


def _parse_special_shapes(rest: str) -> list[LayerRect]:
    shapes: list[LayerRect] = []
    pt_re = re.compile(r"\(\s*(-?\d+|\*)\s+(-?\d+|\*)\s*\)")
    for rm in SPECIAL_ROUTED_HEAD_RE.finditer(rest):
        layer = rm.group(1)
        width = int(rm.group(2))
        half = max(width * 0.5, 1.0)
        pts_raw = pt_re.findall(rm.group(3))
        prev_x: int | None = None
        prev_y: int | None = None
        for sx, sy in pts_raw:
            cur_x = prev_x if sx == "*" else int(sx)
            cur_y = prev_y if sy == "*" else int(sy)
            if cur_x is None or cur_y is None:
                continue
            if prev_x is not None and prev_y is not None:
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
    return shapes


def _parse_net(stmt: str, is_special: bool) -> Net | None:
    m = NET_HEAD_RE.match(stmt)
    if not m:
        return None
    name, rest = m.groups()
    conn_section = re.split(
        r"\+\s+(?:ROUTED|FIXED|COVER|NOSHIELD|SHIELDNET|USE|RECT|POLYGON)\b",
        rest,
        maxsplit=1,
    )[0]
    conns = [NetConnection(target=cm.group(1), pin=cm.group(2)) for cm in NET_CONN_RE.finditer(conn_section)]
    use_m = NET_USE_RE.search(rest)
    shapes = _parse_special_shapes(rest) if is_special else []
    return Net(
        name=name,
        connections=conns,
        is_special=is_special,
        use=use_m.group(1).upper() if use_m else None,
        shapes=shapes,
    )


def parse_def(path: Union[str, Path]) -> DefData:
    """Stream-parse a plain or .gz IEEE DEF file into a DefData model."""
    d = DefData()
    line_iter = iter_clean_lines(path)

    for ln in line_iter:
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

"""Streaming LEF parser supporting multi-LEF, .lef.gz, CLASS, ORIGIN, PIN, and OBS (RECT + POLYGON)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Optional, Union

from def_lef_viewer.model import (
    LayerPolygon,
    LayerRect,
    LefLayerInfo,
    LefLibrary,
    MacroDef,
    MacroPin,
    Rect,
    SiteDef,
)
from def_lef_viewer.parsers.common import (
    FLOAT_NUM_RE,
    RECT_COORDS_RE,
    collect_semicolon_statement,
    iter_clean_lines,
)

MACRO_RE = re.compile(r"^MACRO\s+(\S+)")
SITE_RE = re.compile(r"^SITE\s+(\S+)")
CLASS_RE = re.compile(r"^CLASS\s+(\S+)")
ORIGIN_RE = re.compile(r"^ORIGIN\s+(-?[0-9]*\.?[0-9]+)\s+(-?[0-9]*\.?[0-9]+)")
SIZE_RE = re.compile(r"^SIZE\s+([0-9]*\.?[0-9]+)\s+BY\s+([0-9]*\.?[0-9]+)")
SYMMETRY_RE = re.compile(r"^SYMMETRY\s+(.+?)\s*;")
PIN_RE = re.compile(r"^PIN\s+(\S+)")
DIR_RE = re.compile(r"^DIRECTION\s+(\S+)")
USE_RE = re.compile(r"^USE\s+(\S+)")
LAYER_RE = re.compile(r"^LAYER\s+(\S+)")
LAYER_TYPE_RE = re.compile(r"^TYPE\s+(\S+)")
LAYER_PITCH_RE = re.compile(r"^PITCH\s+([0-9]*\.?[0-9]+)(?:\s+([0-9]*\.?[0-9]+))?")
LAYER_WIDTH_RE = re.compile(r"^WIDTH\s+([0-9]*\.?[0-9]+)")


def _parse_lef_into(path: Union[str, Path], lib: LefLibrary) -> None:
    line_iter = iter_clean_lines(path)
    src = str(path)

    cur_macro: Optional[MacroDef] = None
    cur_pin: Optional[MacroPin] = None
    in_port = False
    in_obs = False
    cur_layer: Optional[str] = None

    cur_site_name: Optional[str] = None
    cur_site_class: str = "CORE"
    cur_site_w: float = 0.0
    cur_site_h: float = 0.0

    cur_tech_layer_name: Optional[str] = None
    cur_tech_layer_type: str = "ROUTING"
    cur_tech_layer_dir: Optional[str] = None
    cur_tech_layer_pitch: Optional[float] = None
    cur_tech_layer_width: Optional[float] = None

    def _flush_pin() -> None:
        nonlocal cur_pin, in_port, cur_layer
        if cur_macro is not None and cur_pin is not None:
            cur_macro.pins[cur_pin.name] = cur_pin
        cur_pin = None
        in_port = False
        cur_layer = None

    def _flush_macro() -> None:
        nonlocal cur_macro, in_obs
        _flush_pin()
        if cur_macro is not None:
            lib.macros[cur_macro.name] = cur_macro
        cur_macro = None
        in_obs = False

    def _flush_site() -> None:
        nonlocal cur_site_name, cur_site_class, cur_site_w, cur_site_h
        if cur_site_name is not None:
            lib.sites[cur_site_name] = SiteDef(
                name=cur_site_name,
                site_class=cur_site_class,
                width_um=cur_site_w,
                height_um=cur_site_h,
            )
        cur_site_name = None
        cur_site_class = "CORE"
        cur_site_w = 0.0
        cur_site_h = 0.0

    def _flush_tech_layer() -> None:
        nonlocal cur_tech_layer_name, cur_tech_layer_type, cur_tech_layer_dir
        nonlocal cur_tech_layer_pitch, cur_tech_layer_width
        if cur_tech_layer_name is not None:
            lib.layers[cur_tech_layer_name] = LefLayerInfo(
                name=cur_tech_layer_name,
                layer_type=cur_tech_layer_type,
                direction=cur_tech_layer_dir,
                pitch_um=cur_tech_layer_pitch,
                width_um=cur_tech_layer_width,
            )
        cur_tech_layer_name = None
        cur_tech_layer_type = "ROUTING"
        cur_tech_layer_dir = None
        cur_tech_layer_pitch = None
        cur_tech_layer_width = None

    for ln in line_iter:
        if cur_macro is None:
            if cur_site_name is not None:
                if ln.startswith("END"):
                    parts = ln.split()
                    target = parts[1] if len(parts) > 1 else None
                    if target == cur_site_name or target is None:
                        _flush_site()
                    continue
                cm = CLASS_RE.match(ln)
                if cm:
                    cur_site_class = cm.group(1).rstrip(";").upper()
                    continue
                sm = SIZE_RE.match(ln)
                if sm:
                    cur_site_w = float(sm.group(1))
                    cur_site_h = float(sm.group(2))
                    continue
                continue

            if cur_tech_layer_name is not None:
                if ln.startswith("END"):
                    parts = ln.split()
                    target = parts[1] if len(parts) > 1 else None
                    if target == cur_tech_layer_name or target is None:
                        _flush_tech_layer()
                    continue
                tm = LAYER_TYPE_RE.match(ln)
                if tm:
                    cur_tech_layer_type = tm.group(1).rstrip(";").upper()
                    continue
                dm = DIR_RE.match(ln)
                if dm:
                    cur_tech_layer_dir = dm.group(1).rstrip(";").upper()
                    continue
                pm = LAYER_PITCH_RE.match(ln)
                if pm:
                    cur_tech_layer_pitch = float(pm.group(1))
                    continue
                wm = LAYER_WIDTH_RE.match(ln)
                if wm:
                    cur_tech_layer_width = float(wm.group(1))
                    continue
                continue

            mm = MACRO_RE.match(ln)
            if mm:
                cur_macro = MacroDef(
                    name=mm.group(1), width_um=0.0, height_um=0.0, source_file=src
                )
                continue

            st_m = SITE_RE.match(ln)
            if st_m:
                cur_site_name = st_m.group(1).rstrip(";")
                cur_site_class = "CORE"
                cur_site_w = 0.0
                cur_site_h = 0.0
                continue

            tl_m = LAYER_RE.match(ln)
            if tl_m and not ln.rstrip().endswith(";"):
                cur_tech_layer_name = tl_m.group(1).rstrip(";")
                cur_tech_layer_type = "ROUTING"
                cur_tech_layer_dir = None
                cur_tech_layer_pitch = None
                cur_tech_layer_width = None
                continue

            continue

        mm = MACRO_RE.match(ln)
        if mm:
            _flush_macro()
            cur_macro = MacroDef(
                name=mm.group(1), width_um=0.0, height_um=0.0, source_file=src
            )
            continue

        if ln.startswith("END"):
            parts = ln.split()
            target = parts[1] if len(parts) > 1 else None
            if in_port and target is None:
                in_port = False
                cur_layer = None
            elif cur_pin is not None and (target == cur_pin.name or target is None):
                _flush_pin()
            elif in_obs and (target is None or target == "OBS"):
                in_obs = False
                cur_layer = None
            elif target == cur_macro.name:
                _flush_macro()
            continue

        if in_obs or in_port:
            lm = LAYER_RE.match(ln)
            if lm:
                cur_layer = lm.group(1).rstrip(";")
                continue
            rm = RECT_COORDS_RE.search(ln)
            if rm and cur_layer:
                rect = Rect(
                    float(rm.group(1)),
                    float(rm.group(2)),
                    float(rm.group(3)),
                    float(rm.group(4)),
                )
                lr = LayerRect(layer=cur_layer, rect=rect)
                if in_obs:
                    cur_macro.obs.append(lr)
                elif cur_pin is not None:
                    cur_pin.rects.append(lr)
                continue
            if ln.startswith("POLYGON") and cur_layer:
                stmt = collect_semicolon_statement(ln, line_iter)
                nums = [float(v) for v in FLOAT_NUM_RE.findall(stmt[len("POLYGON"):])]
                pts = tuple((nums[k], nums[k + 1]) for k in range(0, len(nums) - 1, 2))
                if len(pts) >= 3:
                    lp = LayerPolygon(layer=cur_layer, points=pts)
                    if in_obs:
                        cur_macro.obs_polygons.append(lp)
                    elif cur_pin is not None:
                        cur_pin.polygons.append(lp)
                continue

        if ln.startswith("PORT"):
            in_port = True
            cur_layer = None
            continue

        if ln.startswith("OBS"):
            _flush_pin()
            in_obs = True
            cur_layer = None
            continue

        pm = PIN_RE.match(ln)
        if pm:
            _flush_pin()
            in_obs = False
            cur_pin = MacroPin(name=pm.group(1))
            continue

        if cur_pin is not None:
            dm = DIR_RE.match(ln)
            if dm:
                cur_pin.direction = dm.group(1).rstrip(";").upper()
                continue
            um = USE_RE.match(ln)
            if um:
                cur_pin.use = um.group(1).rstrip(";").upper()
                continue

        cm = CLASS_RE.match(ln)
        if cm:
            cur_macro.macro_class = cm.group(1).rstrip(";").upper()
            continue

        om = ORIGIN_RE.match(ln)
        if om:
            cur_macro.origin_um = (float(om.group(1)), float(om.group(2)))
            continue

        sm = SIZE_RE.match(ln)
        if sm:
            cur_macro.width_um = float(sm.group(1))
            cur_macro.height_um = float(sm.group(2))
            continue

        sym = SYMMETRY_RE.match(ln)
        if sym:
            cur_macro.symmetry = tuple(sym.group(1).split())
            continue

    _flush_site()
    _flush_tech_layer()
    _flush_macro()


def parse_lef_library(
    paths: Union[str, Path, Iterable[Union[str, Path]]],
) -> LefLibrary:
    """Parse one or more LEF/.lef.gz files into a LefLibrary (macros, sites, tech layers)."""
    lib = LefLibrary()
    if isinstance(paths, (str, Path)):
        path_list: list[Union[str, Path]] = [paths]
    else:
        path_list = list(paths)
    for p in path_list:
        if p:
            _parse_lef_into(p, lib)
    return lib


def parse_lef(
    path: Union[str, Path],
    macros: Optional[dict[str, MacroDef]] = None,
) -> dict[str, MacroDef]:
    """Stream-parse a plain or .gz LEF file and merge into `macros`."""
    result = macros if macros is not None else {}
    lib = LefLibrary(macros=result)
    _parse_lef_into(path, lib)
    return result


def parse_lef_files(paths: Iterable[Union[str, Path]]) -> dict[str, MacroDef]:
    """Parse multiple LEF/.lef.gz files in order, merging macro definitions."""
    return parse_lef_library(paths).macros

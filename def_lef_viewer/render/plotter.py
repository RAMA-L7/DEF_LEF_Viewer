"""Batched PatchCollection + LOD Matplotlib renderer with spatial index & incremental layer toggles."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from matplotlib import patches
from matplotlib.artist import Artist
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.lines import Line2D
from matplotlib.text import Text
import numpy as np

from def_lef_viewer.checks.floorplan import Issue
from def_lef_viewer.model import (
    Component,
    DefData,
    LayerPolygon,
    LayerRect,
    MacroDef,
    Rect,
    is_stdcell,
    nearest_die_edge,
    normalize_die_polygon,
    oriented_size,
    polygon_bbox,
    transform_box_point,
    transform_box_polygon,
    transform_box_rect,
    transform_local_point,
    transform_local_rect,
)

COLORS = {
    "die": "#1f2937",
    "placed": "#2ca02c",
    "fixed": "#1f77b4",
    "cover": "#17becf",
    "unplaced": "#d62728",
    "stdcell": "#86efac",
    "halo": "#f59e0b",
    "blockage_place": "#64748b",
    "blockage_route": "#fb7185",
    "region": "#06b6d4",
    "row": "#cbd5e1",
    "pin_in": "#ff7f0e",
    "pin_out": "#9467bd",
    "pin_inout": "#121210",
    "flightline": "#0ea5e9",
    "via": "#d946ef",
    "qa_error": "#ef4444",
    "highlight": "#fde047",
}

METAL_COLORS = {
    "M1": "#2563eb",
    "M2": "#dc2626",
    "M3": "#16a34a",
    "M4": "#d97706",
    "M5": "#9333ea",
    "M6": "#0891b2",
    "M7": "#db2777",
    "M8": "#4f46e5",
    "M9": "#65a30d",
    "M10": "#ea580c",
}


def metal_color(layer: str) -> str:
    """Return a consistent color for a metal/routing layer name."""
    up = layer.upper()
    if up in METAL_COLORS:
        return METAL_COLORS[up]
    digits = "".join(ch for ch in up if ch.isdigit())
    if digits and f"M{digits}" in METAL_COLORS:
        return METAL_COLORS[f"M{digits}"]
    palette = list(METAL_COLORS.values())
    return palette[sum(ord(c) for c in up) % len(palette)]


def matches_query(text: str, query: str) -> bool:
    """Match glob wildcard patterns (*, ?) with literal bus brackets [] or substring."""
    q = query.strip().lower()
    if not q:
        return False
    t = text.lower()
    if "*" in q or "?" in q:
        # Escape regex chars (preserving literal '[' and ']' in bus names), then expand * and ?
        pattern = re.escape(q).replace(r"\*", ".*").replace(r"\?", ".")
        return re.fullmatch(pattern, t) is not None
    return q in t


@dataclass
class LayerVisibility:
    """Toggle state for every visual layer."""

    die: bool = True
    die_vertices: bool = True
    rows: bool = True
    regions: bool = True
    blockages: bool = True
    placed: bool = True
    fixed: bool = True
    unplaced: bool = True
    stdcells: bool = True
    halos: bool = True
    macro_pins: bool = True
    macro_obs: bool = False
    pins_input: bool = True
    pins_output: bool = True
    pins_inout: bool = True
    pin_rects: bool = True
    specialnets: bool = True
    tracks: bool = False
    routed_nets: bool = False
    vias: bool = False
    density_heatmap: bool = False
    flightlines: bool = False
    qa_issues: bool = True
    labels: bool = True
    hidden_metal_layers: set[str] = field(default_factory=set)


@dataclass
class RenderedItem:
    """Interactive pickable entity stored for click/hover inspection."""

    kind: str  # component | pin
    name: str
    bbox: Rect
    details: dict[str, str]


@dataclass
class _LabelEntry:
    x: float
    y: float
    text: str
    short_text: str
    kind: str  # macro | pin
    width_dbu: float
    height_dbu: float
    artist: Optional[Text] = None


class SpatialGrid:
    """Uniform spatial hash grid for O(1) average hit-testing and snap lookup."""

    def __init__(self, bounds: Rect, grid_dim: int = 32) -> None:
        self.bounds = bounds
        self.dim = max(grid_dim, 1)
        self.cell_w = max(bounds.width / self.dim, 1.0)
        self.cell_h = max(bounds.height / self.dim, 1.0)
        self._cells: dict[tuple[int, int], list[RenderedItem]] = {}

    def _cell_range(self, rect: Rect) -> tuple[int, int, int, int]:
        ix0 = max(0, min(self.dim - 1, int((rect.x0 - self.bounds.x0) / self.cell_w)))
        ix1 = max(0, min(self.dim - 1, int((rect.x1 - self.bounds.x0) / self.cell_w)))
        iy0 = max(0, min(self.dim - 1, int((rect.y0 - self.bounds.y0) / self.cell_h)))
        iy1 = max(0, min(self.dim - 1, int((rect.y1 - self.bounds.y0) / self.cell_h)))
        return (ix0, ix1, iy0, iy1)

    def insert(self, item: RenderedItem) -> None:
        ix0, ix1, iy0, iy1 = self._cell_range(item.bbox)
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                self._cells.setdefault((ix, iy), []).append(item)

    def query_point(self, x: float, y: float, pad: float = 0.0) -> list[RenderedItem]:
        ix0, ix1, iy0, iy1 = self._cell_range(Rect(x - pad, y - pad, x + pad, y + pad))
        seen: set[int] = set()
        out: list[RenderedItem] = []
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                for item in self._cells.get((ix, iy), ()):
                    oid = id(item)
                    if oid not in seen:
                        seen.add(oid)
                        out.append(item)
        return out


@dataclass
class RenderScene:
    """Metadata produced by draw_scene for fast LOD updates, hit-testing, and layer toggling."""

    default_xlim: tuple[float, float]
    default_ylim: tuple[float, float]
    die_xlim: tuple[float, float]
    die_ylim: tuple[float, float]
    units: int
    items: list[RenderedItem] = field(default_factory=list)
    labels: list[_LabelEntry] = field(default_factory=list)
    available_layers: list[str] = field(default_factory=list)
    spatial_grid: Optional[SpatialGrid] = None
    layer_artists: dict[str, list[Artist]] = field(default_factory=dict)
    metal_artists: dict[str, list[tuple[str, Artist]]] = field(default_factory=dict)
    highlight_artist: Optional[PatchCollection] = None
    flightline_artist: Optional[LineCollection] = None
    comp_centers: dict[str, tuple[float, float]] = field(default_factory=dict)
    pin_centers: dict[str, tuple[float, float]] = field(default_factory=dict)

    def hit_test(self, x: float, y: float, pin_tol: float) -> Optional[RenderedItem]:
        """Return pin (priority within pin_tol) or component containing (x, y)."""
        candidates = (
            self.spatial_grid.query_point(x, y, pad=pin_tol)
            if self.spatial_grid is not None
            else self.items
        )
        best_pin: Optional[RenderedItem] = None
        best_dist2 = pin_tol * pin_tol
        for item in candidates:
            if item.kind != "pin":
                continue
            cx, cy = item.bbox.center
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 <= best_dist2:
                best_dist2 = d2
                best_pin = item
        if best_pin is not None:
            return best_pin

        for item in reversed(candidates):
            if item.kind != "component":
                continue
            b = item.bbox
            if b.x0 <= x <= b.x1 and b.y0 <= y <= b.y1:
                return item
        return None

    def snap_point(self, x: float, y: float, tol: float) -> tuple[float, float]:
        """Snap (x, y) to nearest pin center/macro corner first, else macro edge within tol."""
        candidates = (
            self.spatial_grid.query_point(x, y, pad=tol)
            if self.spatial_grid is not None
            else self.items
        )
        best_pt = (x, y)
        best_d2 = tol * tol
        found_vertex = False

        # Pass 1: pin centers and macro corners take priority
        for item in candidates:
            if item.kind == "pin":
                cx, cy = item.bbox.center
                d2 = (x - cx) ** 2 + (y - cy) ** 2
                if d2 < best_d2:
                    best_d2 = d2
                    best_pt = (cx, cy)
                    found_vertex = True
            else:
                b = item.bbox
                for px, py in ((b.x0, b.y0), (b.x1, b.y0), (b.x1, b.y1), (b.x0, b.y1)):
                    d2 = (x - px) ** 2 + (y - py) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_pt = (px, py)
                        found_vertex = True

        if found_vertex:
            return best_pt

        # Pass 2: fall back to nearest macro boundary edge
        for item in candidates:
            if item.kind != "component":
                continue
            b = item.bbox
            if b.x0 - tol <= x <= b.x1 + tol and b.y0 - tol <= y <= b.y1 + tol:
                for bx in (b.x0, b.x1):
                    cy_clamped = max(b.y0, min(b.y1, y))
                    d2 = (x - bx) ** 2 + (y - cy_clamped) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_pt = (bx, cy_clamped)
                for by in (b.y0, b.y1):
                    cx_clamped = max(b.x0, min(b.x1, x))
                    d2 = (x - cx_clamped) ** 2 + (y - by) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_pt = (cx_clamped, by)
        return best_pt


def _compute_unplaced_boxes(
    unplaced: list[Component],
    macros: dict[str, MacroDef],
    units: int,
    die_bbox: Rect,
) -> list[tuple[Component, Rect]]:
    if not unplaced:
        return []
    die_w = max(die_bbox.width, units * 100.0)
    gap = max(units * 10.0, die_w * 0.02)
    start_x = die_bbox.x1 + max(die_w * 0.16, units * 40.0)
    cursor_y = die_bbox.y1
    result: list[tuple[Component, Rect]] = []
    for comp in unplaced:
        m = macros.get(comp.cell)
        w_um, h_um = (m.width_um, m.height_um) if m else (10.0, 10.0)
        ew, eh = oriented_size(w_um * units, h_um * units, comp.orient)
        y0 = cursor_y - eh
        result.append((comp, Rect(start_x, y0, start_x + ew, cursor_y)))
        cursor_y = y0 - gap
    return result


def _collect_macro_layer_geoms(
    rects: list[LayerRect],
    polygons: list[LayerPolygon],
    w_dbu: float,
    h_dbu: float,
    ox_dbu: float,
    oy_dbu: float,
    bx0: float,
    by0: float,
    orient: str,
    units: int,
    seen_layers: set[str],
    out_by_layer: dict[str, list[patches.Patch]],
) -> None:
    """Shared helper transforming macro PIN/OBS rects & polygons into chip-space patches."""
    for lr in rects:
        seen_layers.add(lr.layer)
        scaled = Rect(
            lr.rect.x0 * units,
            lr.rect.y0 * units,
            lr.rect.x1 * units,
            lr.rect.y1 * units,
        )
        placed_r = transform_box_rect(
            scaled, w_dbu, h_dbu, bx0, by0, orient, origin_x=ox_dbu, origin_y=oy_dbu
        )
        out_by_layer.setdefault(lr.layer, []).append(
            patches.Rectangle(
                (placed_r.x0, placed_r.y0),
                max(placed_r.width, 1.0),
                max(placed_r.height, 1.0),
            )
        )
    for lp in polygons:
        seen_layers.add(lp.layer)
        scaled_pts = tuple((px * units, py * units) for px, py in lp.points)
        placed_pts = transform_box_polygon(
            scaled_pts, w_dbu, h_dbu, bx0, by0, orient, origin_x=ox_dbu, origin_y=oy_dbu
        )
        out_by_layer.setdefault(lp.layer, []).append(patches.Polygon(placed_pts, closed=True))


def _fit_text(text: str, max_chars: int) -> str:
    if max_chars <= 4 or len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _build_flightline_segments(
    def_data: DefData,
    comp_centers: dict[str, tuple[float, float]],
    pin_centers: dict[str, tuple[float, float]],
    selected_name: Optional[str] = None,
) -> list[list[tuple[float, float]]]:
    segs: list[list[tuple[float, float]]] = []
    nets = def_data.nets
    if selected_name:
        nets = [
            net
            for net in def_data.nets
            if any(
                (c.target == "PIN" and c.pin == selected_name) or c.target == selected_name
                for c in net.connections
            )
        ]
    else:
        nets = def_data.nets[:500]

    for net in nets:
        pts: list[tuple[float, float]] = []
        for conn in net.connections:
            if conn.target == "PIN" and conn.pin in pin_centers:
                pts.append(pin_centers[conn.pin])
            elif conn.target in comp_centers:
                pts.append(comp_centers[conn.target])
        if len(pts) >= 2:
            anchor = pts[0]
            for other in pts[1:]:
                segs.append([anchor, other])
    return segs


def apply_visibility(scene: RenderScene, vis: LayerVisibility) -> None:
    """Update layer and metal-layer artist visibility in-place without rebuilding geometry."""
    attr_map = {
        "die": vis.die,
        "die_vertices": vis.die and vis.die_vertices,
        "rows": vis.rows,
        "regions": vis.regions,
        "blockages": vis.blockages,
        "placed": vis.placed,
        "fixed": vis.fixed,
        "cover": vis.placed,
        "unplaced": vis.unplaced,
        "stdcells": vis.stdcells,
        "halos": vis.halos,
        "pins_input": vis.pins_input,
        "pins_output": vis.pins_output,
        "pins_inout": vis.pins_inout,
        "tracks": vis.tracks,
        "vias": vis.vias,
        "density_heatmap": vis.density_heatmap,
        "flightlines": vis.flightlines,
        "qa_issues": vis.qa_issues,
    }
    for key, artists in scene.layer_artists.items():
        flag = attr_map.get(key, True)
        for art in artists:
            art.set_visible(flag)

    for layer, tagged_artists in scene.metal_artists.items():
        layer_on = layer not in vis.hidden_metal_layers
        for source_kind, art in tagged_artists:
            kind_on = (
                (source_kind == "macro_pins" and vis.macro_pins)
                or (source_kind == "macro_obs" and vis.macro_obs)
                or (source_kind == "pin_rects" and vis.pin_rects)
                or (source_kind == "specialnets" and vis.specialnets)
                or (source_kind == "tracks" and vis.tracks)
                or (source_kind == "routed_nets" and vis.routed_nets)
                or (source_kind == "blockages" and vis.blockages)
            )
            art.set_visible(layer_on and kind_on)


def update_highlights(
    ax: Axes,
    scene: RenderScene,
    def_data: DefData,
    search_query: str = "",
    selected_name: Optional[str] = None,
    flightlines_enabled: bool = False,
) -> None:
    """Update search/selection highlight patches & selected flightlines in-place."""
    if scene.highlight_artist is not None:
        scene.highlight_artist.remove()
        scene.highlight_artist = None

    hl_patches: list[patches.Rectangle] = []
    q = search_query.strip()
    for item in scene.items:
        is_match = bool(q) and (
            matches_query(item.name, q)
            or matches_query(item.details.get("Cell", ""), q)
        )
        if is_match or item.name == selected_name:
            b = item.bbox
            pad = scene.units * 2.0 if item.kind == "pin" else 0.0
            hl_patches.append(
                patches.Rectangle(
                    (b.x0 - pad, b.y0 - pad),
                    max(b.width + 2 * pad, 1.0),
                    max(b.height + 2 * pad, 1.0),
                )
            )
    if hl_patches:
        scene.highlight_artist = ax.add_collection(
            PatchCollection(
                hl_patches,
                facecolors=COLORS["highlight"],
                edgecolors="#ca8a04",
                linewidths=2.4,
                alpha=0.45,
                zorder=10,
            )
        )

    if scene.flightline_artist is not None:
        segs = _build_flightline_segments(
            def_data, scene.comp_centers, scene.pin_centers, selected_name=selected_name
        )
        scene.flightline_artist.set_segments(segs)
        scene.flightline_artist.set_visible(flightlines_enabled and bool(segs))


def draw_scene(
    ax: Axes,
    def_data: DefData,
    macros: dict[str, MacroDef],
    visibility: Optional[LayerVisibility] = None,
    issues: Optional[list[Issue]] = None,
    search_query: str = "",
    selected_name: Optional[str] = None,
    max_lod_labels: int = 80,
) -> RenderScene:
    """Render the complete floorplan into `ax` using batched PatchCollections."""
    vis = visibility or LayerVisibility()
    ax.clear()
    units = max(def_data.units, 1)

    die_poly = normalize_die_polygon(def_data.die_polygon)
    die_bbox = polygon_bbox(die_poly) or Rect(0.0, 0.0, 1000.0 * units, 1000.0 * units)
    all_x = [die_bbox.x0, die_bbox.x1]
    all_y = [die_bbox.y0, die_bbox.y1]

    items: list[RenderedItem] = []
    labels: list[_LabelEntry] = []
    seen_layers: set[str] = set()
    layer_artists: dict[str, list[Artist]] = {}
    metal_artists: dict[str, list[tuple[str, Artist]]] = {}

    def _reg(key: str, art: Artist) -> None:
        layer_artists.setdefault(key, []).append(art)

    def _reg_metal(layer: str, kind: str, art: Artist) -> None:
        metal_artists.setdefault(layer, []).append((kind, art))

    # 1. Die polygon & actual vertices
    if len(die_poly) >= 3:
        _reg(
            "die",
            ax.add_patch(
                patches.Polygon(
                    die_poly,
                    closed=True,
                    fill=False,
                    edgecolor=COLORS["die"],
                    linewidth=2.0,
                    zorder=5,
                )
            ),
        )
        vx = [p[0] for p in die_poly]
        vy = [p[1] for p in die_poly]
        for line in ax.plot(vx, vy, linestyle="none", marker="o", markersize=4.5, color=COLORS["die"], zorder=6):
            _reg("die_vertices", line)
        for px, py in die_poly:
            _reg(
                "die_vertices",
                ax.text(
                    px,
                    py,
                    f"({px},{py})",
                    fontsize=7,
                    va="bottom",
                    ha="left",
                    color=COLORS["die"],
                    bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.65),
                    zorder=7,
                ),
            )

    # 2. Rows (batched)
    if def_data.rows:
        row_patches = [
            patches.Rectangle((r.x, r.y), max(r.num_x * r.step_x, units), max(r.num_y * r.step_y, units))
            for r in def_data.rows
        ]
        if row_patches:
            _reg(
                "rows",
                ax.add_collection(
                    PatchCollection(
                        row_patches,
                        facecolors="none",
                        edgecolors=COLORS["row"],
                        linewidths=0.5,
                        alpha=0.6,
                        zorder=1,
                    )
                ),
            )

    # 2b. Routing tracks (batched, stride-capped for readability & scale)
    if def_data.tracks:
        max_lines_per_grid = 200
        max_total_tracks = 2000
        total_emitted = 0
        tracks_by_layer: dict[Optional[str], list[list[tuple[float, float]]]] = {}
        for tg in def_data.tracks:
            if tg.num_tracks <= 0 or tg.step == 0 or total_emitted >= max_total_tracks:
                continue
            direction = (tg.direction or "").upper()
            if direction not in ("X", "Y"):
                continue
            remaining = max_total_tracks - total_emitted
            cap = min(max_lines_per_grid, remaining)
            stride = max(1, math.ceil(tg.num_tracks / cap))
            segs: list[list[tuple[float, float]]] = []
            for idx in range(0, tg.num_tracks, stride):
                coord = tg.start + idx * tg.step
                if direction == "X":
                    segs.append([(coord, die_bbox.y0), (coord, die_bbox.y1)])
                else:
                    segs.append([(die_bbox.x0, coord), (die_bbox.x1, coord)])
            if not segs:
                continue
            total_emitted += len(segs)
            if tg.layers:
                lay = tg.layers[0]
                seen_layers.add(lay)
                tracks_by_layer.setdefault(lay, []).extend(segs)
            else:
                tracks_by_layer.setdefault(None, []).extend(segs)

        for lay, segs in tracks_by_layer.items():
            color = metal_color(lay) if lay else "#94a3b8"
            lc = ax.add_collection(
                LineCollection(segs, colors=color, linewidths=0.45, linestyles=":", alpha=0.45, zorder=1)
            )
            if lay:
                _reg_metal(lay, "tracks", lc)
            else:
                _reg("tracks", lc)

    # 3. Regions (batched)
    if def_data.regions:
        reg_patches = []
        for reg in def_data.regions:
            for r in reg.rects:
                reg_patches.append(patches.Rectangle((r.x0, r.y0), r.width, r.height))
                labels.append(
                    _LabelEntry(r.x0, r.y1, f"REGION: {reg.name}", f"REG:{reg.name}", "macro", r.width, r.height)
                )
        if reg_patches:
            _reg(
                "regions",
                ax.add_collection(
                    PatchCollection(
                        reg_patches,
                        facecolors=COLORS["region"],
                        edgecolors=COLORS["region"],
                        linewidths=1.2,
                        linestyles="--",
                        alpha=0.12,
                        zorder=2,
                    )
                ),
            )

    # 4. Blockages (batched, including polygon blockages)
    if def_data.blockages:
        place_blk: list[patches.Patch] = []
        route_blk_by_layer: dict[str, list[patches.Patch]] = {}
        for blk in def_data.blockages:
            shapes: list[patches.Patch] = [
                patches.Rectangle((r.x0, r.y0), r.width, r.height) for r in blk.rects
            ]
            shapes.extend(patches.Polygon(pts, closed=True) for pts in blk.polygons if len(pts) >= 3)
            if blk.kind == "PLACEMENT":
                place_blk.extend(shapes)
            else:
                lay = blk.layer or "ROUTING"
                seen_layers.add(lay)
                route_blk_by_layer.setdefault(lay, []).extend(shapes)
        if place_blk:
            _reg(
                "blockages",
                ax.add_collection(
                    PatchCollection(
                        place_blk,
                        facecolors=COLORS["blockage_place"],
                        edgecolors=COLORS["blockage_place"],
                        linewidths=0.9,
                        hatch="///",
                        alpha=0.22,
                        zorder=2,
                    )
                ),
            )
        for lay, plist in route_blk_by_layer.items():
            _reg_metal(
                lay,
                "blockages",
                ax.add_collection(
                    PatchCollection(
                        plist,
                        facecolors=COLORS["blockage_route"],
                        edgecolors=COLORS["blockage_route"],
                        linewidths=0.9,
                        hatch="\\\\\\",
                        alpha=0.2,
                        zorder=2,
                    )
                ),
            )

    # 5. Components (macros vs stdcells) + Halos + Macro LEF PIN/OBS
    placed_comps: list[tuple[Component, Rect]] = []
    unplaced_comps: list[Component] = []
    for comp in def_data.components:
        if comp.status == "UNPLACED" or comp.x is None or comp.y is None:
            unplaced_comps.append(comp)
        else:
            m = macros.get(comp.cell)
            w_um, h_um = (m.width_um, m.height_um) if m else (10.0, 10.0)
            ew, eh = oriented_size(w_um * units, h_um * units, comp.orient)
            placed_comps.append((comp, Rect(comp.x, comp.y, comp.x + ew, comp.y + eh)))

    unplaced_boxes = _compute_unplaced_boxes(unplaced_comps, macros, units, die_bbox)

    comp_groups: dict[str, list[patches.Rectangle]] = {
        "placed": [],
        "fixed": [],
        "cover": [],
        "unplaced": [],
        "stdcells": [],
    }
    halo_patches: list[patches.Rectangle] = []
    orient_segments: list[list[tuple[float, float]]] = []
    macro_layer_rects: dict[str, list[patches.Patch]] = {}
    macro_obs_rects: dict[str, list[patches.Patch]] = {}
    comp_centers: dict[str, tuple[float, float]] = {}
    stdcell_xs: list[float] = []
    stdcell_ys: list[float] = []

    def _process_component(comp: Component, bbox: Rect, is_unplaced: bool) -> None:
        all_x.extend((bbox.x0, bbox.x1))
        all_y.extend((bbox.y0, bbox.y1))
        comp_centers[comp.inst] = bbox.center

        m = macros.get(comp.cell)
        std = is_stdcell(comp, macros)
        if is_unplaced:
            group_key = "unplaced"
        elif std:
            group_key = "stdcells"
            stdcell_xs.append(bbox.center[0])
            stdcell_ys.append(bbox.center[1])
        elif comp.status == "FIXED":
            group_key = "fixed"
        elif comp.status == "COVER":
            group_key = "cover"
        else:
            group_key = "placed"

        w_um, h_um = (m.width_um, m.height_um) if m else (10.0, 10.0)
        details = {
            "Type": "Standard Cell" if std else "Macro / Block",
            "Instance": comp.inst,
            "Cell": comp.cell,
            "Class": m.macro_class if m else "UNKNOWN (Missing LEF)",
            "Status": comp.status,
            "Orientation": comp.orient,
            "Position (DBU)": f"({int(bbox.x0)}, {int(bbox.y0)})" if not is_unplaced else "UNPLACED",
            "Position (um)": f"({bbox.x0 / units:.3f}, {bbox.y0 / units:.3f})" if not is_unplaced else "UNPLACED",
            "Size (um)": f"{bbox.width / units:.3f} x {bbox.height / units:.3f}",
            "Size (DBU)": f"{int(bbox.width)} x {int(bbox.height)}",
            "Halo (L,B,R,T DBU)": str(comp.halo) if comp.halo else "None",
        }
        items.append(RenderedItem(kind="component", name=comp.inst, bbox=bbox, details=details))

        comp_groups[group_key].append(patches.Rectangle((bbox.x0, bbox.y0), bbox.width, bbox.height))

        # Pin-1 / origin corner chamfer indicator (skip for tiny stdcells)
        if not std:
            w_dbu, h_dbu = w_um * units, h_um * units
            ox_dbu, oy_dbu = (m.origin_um[0] * units, m.origin_um[1] * units) if m else (0.0, 0.0)
            ox, oy = transform_box_point(0.0, 0.0, w_dbu, h_dbu, bbox.x0, bbox.y0, comp.orient, ox_dbu, oy_dbu)
            # Clamp corner tick to bbox corner nearest transformed origin
            cx_corner = bbox.x0 if abs(ox - bbox.x0) <= abs(ox - bbox.x1) else bbox.x1
            cy_corner = bbox.y0 if abs(oy - bbox.y0) <= abs(oy - bbox.y1) else bbox.y1
            tick = min(bbox.width, bbox.height) * 0.14
            cx_dir = 1.0 if cx_corner == bbox.x0 else -1.0
            cy_dir = 1.0 if cy_corner == bbox.y0 else -1.0
            orient_segments.append([(cx_corner + cx_dir * tick, cy_corner), (cx_corner, cy_corner + cy_dir * tick)])

            if m is not None:
                for mpin in m.pins.values():
                    _collect_macro_layer_geoms(
                        mpin.rects, mpin.polygons, w_dbu, h_dbu, ox_dbu, oy_dbu,
                        bbox.x0, bbox.y0, comp.orient, units, seen_layers, macro_layer_rects
                    )
                _collect_macro_layer_geoms(
                    m.obs, m.obs_polygons, w_dbu, h_dbu, ox_dbu, oy_dbu,
                    bbox.x0, bbox.y0, comp.orient, units, seen_layers, macro_obs_rects
                )

        if comp.halo and not is_unplaced:
            hb = bbox.expanded(*comp.halo)
            halo_patches.append(patches.Rectangle((hb.x0, hb.y0), hb.width, hb.height))
            all_x.extend((hb.x0, hb.x1))
            all_y.extend((hb.y0, hb.y1))

        if not std:
            short_inst = os.path.basename(comp.inst)
            extra = "\n(UNPLACED)" if is_unplaced else f" [{comp.orient}]"
            full_lbl = f"{short_inst}\n{comp.cell}{extra}"
            fit_lbl = f"{_fit_text(short_inst, 24)}\n{_fit_text(comp.cell, 22)}{extra}"
            labels.append(
                _LabelEntry(
                    x=bbox.x0 + bbox.width * 0.03,
                    y=bbox.y0 + bbox.height * 0.5,
                    text=full_lbl,
                    short_text=fit_lbl,
                    kind="macro",
                    width_dbu=bbox.width,
                    height_dbu=bbox.height,
                )
            )

    for comp, bbox in placed_comps:
        _process_component(comp, bbox, is_unplaced=False)
    for comp, bbox in unplaced_boxes:
        _process_component(comp, bbox, is_unplaced=True)

    if halo_patches:
        _reg(
            "halos",
            ax.add_collection(
                PatchCollection(
                    halo_patches,
                    facecolors="none",
                    edgecolors=COLORS["halo"],
                    linewidths=1.0,
                    linestyles=":",
                    alpha=0.85,
                    zorder=3,
                )
            ),
        )

    status_styles = {
        "placed": (COLORS["placed"], "-", 0.55),
        "fixed": (COLORS["fixed"], "-", 0.55),
        "cover": (COLORS["cover"], "-", 0.55),
        "unplaced": (COLORS["unplaced"], "--", 0.35),
        "stdcells": (COLORS["stdcell"], "-", 0.45),
    }
    for key, plist in comp_groups.items():
        if not plist:
            continue
        col, ls, alpha = status_styles[key]
        _reg(
            key,
            ax.add_collection(
                PatchCollection(
                    plist,
                    facecolors=col,
                    edgecolors=col,
                    linewidths=1.1 if key != "stdcells" else 0.4,
                    linestyles=ls,
                    alpha=alpha,
                    zorder=4 if key != "stdcells" else 3,
                )
            ),
        )

    if orient_segments:
        _reg("placed", ax.add_collection(LineCollection(orient_segments, colors="#0f172a", linewidths=1.2, zorder=5)))

    # 5b. Optional 2D stdcell density heatmap overlay (via numpy.histogram2d + imshow)
    if stdcell_xs and die_bbox.width > 0 and die_bbox.height > 0:
        hist, _, _ = np.histogram2d(
            stdcell_xs,
            stdcell_ys,
            bins=(32, 32),
            range=[[die_bbox.x0, die_bbox.x1], [die_bbox.y0, die_bbox.y1]],
        )
        if hist.max() > 0:
            im = ax.imshow(
                hist.T,
                origin="lower",
                extent=[die_bbox.x0, die_bbox.x1, die_bbox.y0, die_bbox.y1],
                cmap="YlOrRd",
                alpha=0.5,
                interpolation="nearest",
                aspect="equal",
                zorder=2,
            )
            _reg("density_heatmap", im)

    for layer, plist in macro_obs_rects.items():
        mc = metal_color(layer)
        _reg_metal(
            layer,
            "macro_obs",
            ax.add_collection(
                PatchCollection(plist, facecolors=mc, edgecolors=mc, linewidths=0.4, alpha=0.25, zorder=5)
            ),
        )

    for layer, plist in macro_layer_rects.items():
        mc = metal_color(layer)
        _reg_metal(
            layer,
            "macro_pins",
            ax.add_collection(
                PatchCollection(plist, facecolors=mc, edgecolors="k", linewidths=0.4, alpha=0.8, zorder=6)
            ),
        )

    # 6. SpecialNets (PDN shapes)
    if def_data.specialnets:
        sn_by_layer: dict[str, list[patches.Rectangle]] = {}
        for snet in def_data.specialnets:
            for lr in snet.shapes:
                seen_layers.add(lr.layer)
                sn_by_layer.setdefault(lr.layer, []).append(
                    patches.Rectangle((lr.rect.x0, lr.rect.y0), lr.rect.width, lr.rect.height)
                )
        for layer, plist in sn_by_layer.items():
            mc = metal_color(layer)
            _reg_metal(
                layer,
                "specialnets",
                ax.add_collection(
                    PatchCollection(plist, facecolors=mc, edgecolors=mc, linewidths=0.3, alpha=0.4, zorder=3)
                ),
            )

    # 6b. Routed signal nets (wire shapes)
    if def_data.nets:
        max_routed_shapes = 5000
        routed_count = 0
        rn_by_layer: dict[str, list[patches.Rectangle]] = {}
        for net in def_data.nets:
            if not net.shapes:
                continue
            for lr in net.shapes:
                if routed_count >= max_routed_shapes:
                    break
                seen_layers.add(lr.layer)
                rn_by_layer.setdefault(lr.layer, []).append(
                    patches.Rectangle(
                        (lr.rect.x0, lr.rect.y0),
                        max(lr.rect.width, 1.0),
                        max(lr.rect.height, 1.0),
                    )
                )
                routed_count += 1
            if routed_count >= max_routed_shapes:
                break
        for layer, plist in rn_by_layer.items():
            mc = metal_color(layer)
            _reg_metal(
                layer,
                "routed_nets",
                ax.add_collection(
                    PatchCollection(plist, facecolors=mc, edgecolors=mc, linewidths=0.25, alpha=0.65, zorder=4)
                ),
            )

    # 6c. Vias / Cut layers (batched, capped at 5,000 vias)
    die_span = max(die_bbox.width, die_bbox.height, float(units))
    max_vias = 5000
    via_patches: list[patches.Rectangle] = []
    via_count = 0
    via_half = max(die_span * 0.0015, float(units) * 0.1)
    for net_list in (def_data.nets, def_data.specialnets):
        if via_count >= max_vias:
            break
        for net in net_list:
            if not net.vias:
                continue
            for via_name, vx, vy in net.vias:
                if via_count >= max_vias:
                    break
                vdef = def_data.vias.get(via_name)
                if vdef is not None and vdef.layers:
                    for lr in vdef.layers:
                        via_patches.append(
                            patches.Rectangle(
                                (vx + lr.rect.x0, vy + lr.rect.y0),
                                max(lr.rect.width, 1.0),
                                max(lr.rect.height, 1.0),
                            )
                        )
                else:
                    via_patches.append(
                        patches.Rectangle(
                            (vx - via_half, vy - via_half),
                            via_half * 2.0,
                            via_half * 2.0,
                        )
                    )
                via_count += 1
            if via_count >= max_vias:
                break
    if via_patches:
        _reg(
            "vias",
            ax.add_collection(
                PatchCollection(
                    via_patches,
                    facecolors=COLORS["via"],
                    edgecolors="#0f172a",
                    linewidths=0.35,
                    alpha=0.85,
                    zorder=5,
                )
            ),
        )

    # 7. I/O Pins (triangles + DEF LAYER rects & polygons)
    tri_radius = die_span * 0.004
    pin_tris: dict[str, list[patches.RegularPolygon]] = {"INPUT": [], "OUTPUT": [], "INOUT": []}
    pin_layer_shapes: dict[str, list[patches.Patch]] = {}
    pin_centers: dict[str, tuple[float, float]] = {}

    for pin in def_data.pins:
        if pin.x is None or pin.y is None or pin.status == "UNPLACED":
            continue
        pin_centers[pin.name] = (float(pin.x), float(pin.y))
        direction = (pin.direction or "INOUT").upper()
        if direction not in pin_tris:
            direction = "INOUT"

        layers_str = ", ".join(
            sorted({lr.layer for lr in pin.layer_rects} | {lp.layer for lp in pin.layer_polygons})
        ) or "None"
        pin_bbox = Rect(pin.x - tri_radius, pin.y - tri_radius, pin.x + tri_radius, pin.y + tri_radius)
        items.append(
            RenderedItem(
                kind="pin",
                name=pin.name,
                bbox=pin_bbox,
                details={
                    "Type": "I/O Pin",
                    "Name": pin.name,
                    "Net": pin.net or pin.name,
                    "Direction": pin.direction or "UNKNOWN",
                    "Use": pin.use or "SIGNAL",
                    "Position (DBU)": f"({pin.x}, {pin.y})",
                    "Position (um)": f"({pin.x / units:.3f}, {pin.y / units:.3f})",
                    "Orientation": pin.orient,
                    "Ports": str(1 + len(pin.extra_ports)),
                    "Layers": layers_str,
                },
            )
        )

        edge, _ = nearest_die_edge((pin.x, pin.y), die_poly)
        rot = {"top": 0, "right": -90, "bottom": 180, "left": 90}[edge]
        pin_tris[direction].append(
            patches.RegularPolygon(
                (pin.x, pin.y), numVertices=3, radius=tri_radius, orientation=math.radians(rot)
            )
        )

        for lr in pin.layer_rects:
            seen_layers.add(lr.layer)
            placed_r = transform_local_rect(lr.rect, pin.x, pin.y, pin.orient)
            pin_layer_shapes.setdefault(lr.layer, []).append(
                patches.Rectangle(
                    (placed_r.x0, placed_r.y0), max(placed_r.width, 1.0), max(placed_r.height, 1.0)
                )
            )
        for lp in pin.layer_polygons:
            seen_layers.add(lp.layer)
            pts = [transform_local_point(px, py, pin.x, pin.y, pin.orient) for px, py in lp.points]
            pin_layer_shapes.setdefault(lp.layer, []).append(patches.Polygon(pts, closed=True))

        labels.append(
            _LabelEntry(
                x=float(pin.x),
                y=float(pin.y),
                text=pin.name,
                short_text=pin.name,
                kind="pin",
                width_dbu=tri_radius * 4,
                height_dbu=tri_radius * 4,
            )
        )

    for layer, plist in pin_layer_shapes.items():
        mc = metal_color(layer)
        _reg_metal(
            layer,
            "pin_rects",
            ax.add_collection(
                PatchCollection(plist, facecolors=mc, edgecolors="k", linewidths=0.3, alpha=0.85, zorder=7)
            ),
        )

    pin_colors = {"INPUT": COLORS["pin_in"], "OUTPUT": COLORS["pin_out"], "INOUT": COLORS["pin_inout"]}
    pin_layer_keys = {"INPUT": "pins_input", "OUTPUT": "pins_output", "INOUT": "pins_inout"}
    for dkey, plist in pin_tris.items():
        if not plist:
            continue
        _reg(
            pin_layer_keys[dkey],
            ax.add_collection(
                PatchCollection(
                    plist, facecolors=pin_colors[dkey], edgecolors="k", linewidths=0.5, alpha=0.9, zorder=8
                )
            ),
        )

    # 8. Flightlines collection (dynamically updated on selection)
    flight_segs = _build_flightline_segments(
        def_data, comp_centers, pin_centers, selected_name=selected_name
    )
    flight_artist = ax.add_collection(
        LineCollection(flight_segs, colors=COLORS["flightline"], linewidths=0.75, alpha=0.55, zorder=6)
    )
    _reg("flightlines", flight_artist)

    # 9. QA issue overlays
    if issues:
        qa_rects = [
            patches.Rectangle(
                (iss.rect.x0, iss.rect.y0), max(iss.rect.width, tri_radius), max(iss.rect.height, tri_radius)
            )
            for iss in issues
            if iss.rect is not None
        ]
        if qa_rects:
            _reg(
                "qa_issues",
                ax.add_collection(
                    PatchCollection(
                        qa_rects,
                        facecolors="none",
                        edgecolors=COLORS["qa_error"],
                        linewidths=2.0,
                        linestyles="-",
                        alpha=0.95,
                        zorder=9,
                    )
                ),
            )

    # 10. Viewport bounds covering die AND unplaced bin + spatial grid
    full_xmin, full_xmax = min(all_x), max(all_x)
    full_ymin, full_ymax = min(all_y), max(all_y)
    span_x = max(full_xmax - full_xmin, float(units))
    span_y = max(full_ymax - full_ymin, float(units))
    default_xlim = (full_xmin - span_x * 0.06, full_xmax + span_x * 0.06)
    default_ylim = (full_ymin - span_y * 0.08, full_ymax + span_y * 0.08)

    die_span_x = max(die_bbox.width, float(units))
    die_span_y = max(die_bbox.height, float(units))
    die_xlim = (die_bbox.x0 - die_span_x * 0.06, die_bbox.x1 + die_span_x * 0.06)
    die_ylim = (die_bbox.y0 - die_span_y * 0.08, die_bbox.y1 + die_span_y * 0.08)

    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(*default_xlim)
    ax.set_ylim(*default_ylim)
    ax.set_xlabel(f"DEF units (DBU). 1 micron = {units} DBU")
    ax.set_ylabel("DBU")
    ax.set_title(f"Design: {def_data.design or 'Unnamed'} | Macros & I/O Ports")

    handles = [
        patches.Patch(color=COLORS["placed"], alpha=0.55, label="PLACED"),
        patches.Patch(color=COLORS["fixed"], alpha=0.55, label="FIXED"),
        patches.Patch(color=COLORS["unplaced"], alpha=0.35, label="UNPLACED"),
        Line2D([0], [0], marker=(3, 0, 0), color="w", label="PIN INPUT", markerfacecolor=COLORS["pin_in"], markersize=9, markeredgecolor="k"),
        Line2D([0], [0], marker=(3, 0, 0), color="w", label="PIN OUTPUT", markerfacecolor=COLORS["pin_out"], markersize=9, markeredgecolor="k"),
        Line2D([0], [0], marker=(3, 0, 0), color="w", label="PIN INOUT", markerfacecolor=COLORS["pin_inout"], markersize=9, markeredgecolor="k"),
    ]
    if halo_patches:
        handles.append(Line2D([0], [0], color=COLORS["halo"], linestyle=":", linewidth=1.5, label="HALO"))
    if any(iss.rect is not None for iss in (issues or [])):
        handles.append(Line2D([0], [0], color=COLORS["qa_error"], linewidth=2.0, label="QA ISSUE"))
    ax.legend(handles=handles, loc="upper right", fontsize=7, framealpha=0.8)

    grid = SpatialGrid(Rect(full_xmin, full_ymin, full_xmax, full_ymax))
    for item in items:
        grid.insert(item)

    scene = RenderScene(
        default_xlim=default_xlim,
        default_ylim=default_ylim,
        die_xlim=die_xlim,
        die_ylim=die_ylim,
        units=units,
        items=items,
        labels=labels,
        available_layers=sorted(seen_layers),
        spatial_grid=grid,
        layer_artists=layer_artists,
        metal_artists=metal_artists,
        flightline_artist=flight_artist,
        comp_centers=comp_centers,
        pin_centers=pin_centers,
    )
    apply_visibility(scene, vis)
    update_highlights(
        ax, scene, def_data, search_query=search_query, selected_name=selected_name, flightlines_enabled=vis.flightlines
    )
    if vis.labels:
        update_lod(ax, scene, show_labels=True, max_labels=max_lod_labels)
    return scene


def update_lod(
    ax: Axes,
    scene: RenderScene,
    show_labels: bool = True,
    max_labels: int = 80,
) -> None:
    """Create/toggle zoom-dependent text labels so large designs stay fast & legible."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    view_w = max(abs(x1 - x0), 1.0)
    view_h = max(abs(y1 - y0), 1.0)

    if not show_labels:
        for entry in scene.labels:
            if entry.artist is not None:
                entry.artist.set_visible(False)
        return

    visible_pins = sum(
        1 for e in scene.labels if e.kind == "pin" and x0 <= e.x <= x1 and y0 <= e.y <= y1
    )
    pin_budget_ok = visible_pins <= max_labels
    min_pin_dx = view_w * 0.055
    min_pin_dy = view_h * 0.025
    placed_pin_labels: list[tuple[float, float]] = []

    visible_macros = 0
    for entry in scene.labels:
        in_view = x0 <= entry.x <= x1 and y0 <= entry.y <= y1
        if not in_view:
            if entry.artist is not None:
                entry.artist.set_visible(False)
            continue

        if entry.kind == "pin":
            if not pin_budget_ok:
                should_show = False
            else:
                too_close = any(
                    abs(entry.x - px) < min_pin_dx and abs(entry.y - py) < min_pin_dy
                    for px, py in placed_pin_labels
                )
                should_show = not too_close
                if should_show:
                    placed_pin_labels.append((entry.x, entry.y))
        else:
            rel_w = entry.width_dbu / view_w
            rel_h = entry.height_dbu / view_h
            should_show = (rel_w >= 0.035 and rel_h >= 0.02) and visible_macros < max_labels
            if should_show:
                visible_macros += 1

        if should_show:
            # Use compact ellipsized text when macro occupies <30% of viewport width
            display_txt = (
                entry.short_text
                if entry.kind == "macro" and (entry.width_dbu / view_w) < 0.30
                else entry.text
            )
            if entry.artist is None:
                if entry.kind == "pin":
                    entry.artist = ax.text(
                        entry.x,
                        entry.y,
                        display_txt,
                        fontsize=6,
                        color="black",
                        va="center",
                        ha="center",
                        clip_on=True,
                        bbox=dict(boxstyle="round,pad=0.08", fc="white", ec="none", alpha=0.65),
                        zorder=11,
                    )
                else:
                    entry.artist = ax.text(
                        entry.x,
                        entry.y,
                        display_txt,
                        fontsize=7,
                        color="black",
                        va="center",
                        ha="left",
                        clip_on=True,
                        zorder=11,
                    )
            else:
                entry.artist.set_text(display_txt)
                entry.artist.set_visible(True)
        elif entry.artist is not None:
            entry.artist.set_visible(False)

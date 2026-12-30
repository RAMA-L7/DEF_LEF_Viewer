"""Core data structures and rectilinear geometry helpers for DEF/LEF floorplans."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

VALID_ORIENTS = ("N", "S", "E", "W", "FN", "FS", "FE", "FW")
SWAPPED_ORIENTS = frozenset(("E", "W", "FE", "FW"))


@dataclass(frozen=True)
class Rect:
    """Axis-aligned rectangle with normalized coordinates (x0 <= x1, y0 <= y1)."""

    x0: float
    y0: float
    x1: float
    y1: float

    def __post_init__(self) -> None:
        if self.x0 > self.x1:
            object.__setattr__(self, "x0", self.x1)
            object.__setattr__(self, "x1", self.x0)
        if self.y0 > self.y1:
            object.__setattr__(self, "y0", self.y1)
            object.__setattr__(self, "y1", self.y0)

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x0 + self.x1) * 0.5, (self.y0 + self.y1) * 0.5)

    def intersects(self, other: "Rect", tol: float = 0.0) -> bool:
        """Return True if rectangles have strictly positive overlap (beyond tol)."""
        return (
            min(self.x1, other.x1) - max(self.x0, other.x0) > tol
            and min(self.y1, other.y1) - max(self.y0, other.y0) > tol
        )

    def overlap_rect(self, other: "Rect") -> Optional["Rect"]:
        """Return the intersection rectangle if non-degenerate, else None."""
        ox0 = max(self.x0, other.x0)
        oy0 = max(self.y0, other.y0)
        ox1 = min(self.x1, other.x1)
        oy1 = min(self.y1, other.y1)
        if ox1 > ox0 and oy1 > oy0:
            return Rect(ox0, oy0, ox1, oy1)
        return None

    def expanded(self, left: float, bottom: float, right: float, top: float) -> "Rect":
        """Return a new Rect expanded outward by the given margins."""
        return Rect(self.x0 - left, self.y0 - bottom, self.x1 + right, self.y1 + top)


@dataclass(frozen=True)
class LayerRect:
    """Rectangle associated with a physical metal/via layer."""

    layer: str
    rect: Rect


@dataclass(frozen=True)
class LayerPolygon:
    """Polygon associated with a physical metal/via layer."""

    layer: str
    points: tuple[tuple[float, float], ...]


@dataclass
class MacroPin:
    """LEF macro pin definition with direction and port geometry (microns)."""

    name: str
    direction: Optional[str] = None
    use: Optional[str] = None
    rects: list[LayerRect] = field(default_factory=list)
    polygons: list[LayerPolygon] = field(default_factory=list)


@dataclass
class MacroDef:
    """LEF MACRO definition (dimensions in microns)."""

    name: str
    width_um: float
    height_um: float
    macro_class: str = "BLOCK"
    origin_um: tuple[float, float] = (0.0, 0.0)
    symmetry: tuple[str, ...] = ()
    pins: dict[str, MacroPin] = field(default_factory=dict)
    obs: list[LayerRect] = field(default_factory=list)
    obs_polygons: list[LayerPolygon] = field(default_factory=list)
    source_file: Optional[str] = None


@dataclass
class Component:
    """DEF component (macro or standard cell instance)."""

    inst: str
    cell: str
    status: str  # UNPLACED | PLACED | FIXED | COVER
    x: Optional[int] = None
    y: Optional[int] = None
    orient: str = "N"
    halo: Optional[tuple[int, int, int, int]] = None  # (left, bottom, right, top) DBU
    halo_soft: bool = False


@dataclass
class Pin:
    """DEF top-level I/O pin (supports multi-PORT pins)."""

    name: str
    net: Optional[str] = None
    direction: Optional[str] = None
    use: Optional[str] = None
    status: Optional[str] = None
    x: Optional[int] = None
    y: Optional[int] = None
    orient: str = "N"
    layer_rects: list[LayerRect] = field(default_factory=list)
    layer_polygons: list[LayerPolygon] = field(default_factory=list)
    extra_ports: list[tuple[int, int, str]] = field(default_factory=list)


@dataclass
class Row:
    """DEF standard-cell / macro placement row."""

    name: str
    site: str
    x: int
    y: int
    orient: str
    num_x: int
    num_y: int
    step_x: int
    step_y: int


@dataclass
class Blockage:
    """DEF placement or routing blockage."""

    kind: str  # PLACEMENT | ROUTING
    rects: list[Rect] = field(default_factory=list)
    polygons: list[tuple[tuple[float, float], ...]] = field(default_factory=list)
    layer: Optional[str] = None
    component: Optional[str] = None
    soft: bool = False
    partial: Optional[float] = None


@dataclass
class Region:
    """DEF region / voltage area."""

    name: str
    region_type: Optional[str] = None  # FENCE | GUIDE
    rects: list[Rect] = field(default_factory=list)


@dataclass
class Group:
    """DEF instance group."""

    name: str
    patterns: list[str] = field(default_factory=list)
    region: Optional[str] = None


@dataclass(frozen=True)
class NetConnection:
    """Endpoint on a DEF net: ('PIN', pin_name) or (inst_name, pin_name)."""

    target: str
    pin: str


@dataclass(frozen=True)
class TrackGrid:
    """DEF TRACKS definition for routing grid visualization."""

    direction: str  # X | Y
    start: int
    num_tracks: int
    step: int
    layers: tuple[str, ...] = ()


@dataclass(frozen=True)
class GCellGrid:
    """DEF GCELLGRID definition for global routing congestion bins."""

    direction: str  # X | Y
    start: int
    num_cells: int
    step: int


@dataclass(frozen=True)
class ViaDef:
    """DEF VIAS definition mapping via name to layer rectangles (DBU)."""

    name: str
    layers: tuple[LayerRect, ...] = ()


@dataclass(frozen=True)
class LefLayerInfo:
    """LEF tech LAYER metadata for routing direction, pitch, and width."""

    name: str
    layer_type: str = "ROUTING"  # ROUTING | CUT | MASTERSLICE | OVERLAP
    direction: Optional[str] = None  # HORIZONTAL | VERTICAL
    pitch_um: Optional[float] = None
    width_um: Optional[float] = None


@dataclass(frozen=True)
class SiteDef:
    """LEF SITE definition for placement rows."""

    name: str
    site_class: str = "CORE"
    width_um: float = 0.0
    height_um: float = 0.0


@dataclass
class LefLibrary:
    """Combined LEF library containing macros, sites, and tech layer metadata."""

    macros: dict[str, MacroDef] = field(default_factory=dict)
    sites: dict[str, SiteDef] = field(default_factory=dict)
    layers: dict[str, LefLayerInfo] = field(default_factory=dict)


@dataclass
class Net:
    """DEF signal or special net."""

    name: str
    connections: list[NetConnection] = field(default_factory=list)
    is_special: bool = False
    use: Optional[str] = None
    shapes: list[LayerRect] = field(default_factory=list)
    vias: list[tuple[str, int, int]] = field(default_factory=list)  # (via_name, x, y)


@dataclass
class DefData:
    """Complete parsed DEF design representation."""

    design: Optional[str] = None
    version: Optional[str] = None
    units: int = 1000
    die_polygon: list[tuple[int, int]] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    pins: list[Pin] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    tracks: list[TrackGrid] = field(default_factory=list)
    gcell_grids: list[GCellGrid] = field(default_factory=list)
    vias: dict[str, ViaDef] = field(default_factory=dict)
    ndr_names: list[str] = field(default_factory=list)
    blockages: list[Blockage] = field(default_factory=list)
    regions: list[Region] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    nets: list[Net] = field(default_factory=list)
    specialnets: list[Net] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ------------------------- Geometry & Orientation -------------------------

def is_stdcell(comp: Component, macros: dict[str, MacroDef]) -> bool:
    """Return True when the component's LEF macro has CLASS CORE."""
    m = macros.get(comp.cell)
    return m is not None and m.macro_class == "CORE"


def oriented_size(width: float, height: float, orient: str) -> tuple[float, float]:
    """Return (effective_width, effective_height) after DEF orientation."""
    if (orient or "N").upper() in SWAPPED_ORIENTS:
        return (height, width)
    return (width, height)


def component_bbox(
    comp: Component,
    macros: dict[str, MacroDef],
    units: int,
    fallback_um: tuple[float, float] = (10.0, 10.0),
) -> Optional[Rect]:
    """Compute placed component bounding box in DBU, respecting LEF size and orient."""
    if comp.x is None or comp.y is None or comp.status == "UNPLACED":
        return None
    m = macros.get(comp.cell)
    w_um, h_um = (m.width_um, m.height_um) if m else fallback_um
    ew, eh = oriented_size(w_um * units, h_um * units, comp.orient)
    return Rect(comp.x, comp.y, comp.x + ew, comp.y + eh)


def transform_box_point(
    lx: float,
    ly: float,
    w: float,
    h: float,
    px: float,
    py: float,
    orient: str,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> tuple[float, float]:
    """Transform macro-local point (lx, ly) into placed chip coordinates.

    `origin_x, origin_y` shifts LEF macro coordinates into `[0, w] x [0, h]`
    before applying placement orientation and translation `(px, py)`.
    """
    nx = lx + origin_x
    ny = ly + origin_y
    o = (orient or "N").upper()
    if o == "N":
        return (px + nx, py + ny)
    if o == "FN":
        return (px + (w - nx), py + ny)
    if o == "S":
        return (px + (w - nx), py + (h - ny))
    if o == "FS":
        return (px + nx, py + (h - ny))
    if o == "W":
        return (px + (h - ny), py + nx)
    if o == "E":
        return (px + ny, py + (w - nx))
    if o == "FE":
        return (px + ny, py + nx)
    if o == "FW":
        return (px + (h - ny), py + (w - nx))
    return (px + nx, py + ny)


def transform_box_rect(
    rect: Rect,
    w: float,
    h: float,
    px: float,
    py: float,
    orient: str,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> Rect:
    """Transform macro-local rectangle into placed chip coordinates."""
    x0, y0 = transform_box_point(rect.x0, rect.y0, w, h, px, py, orient, origin_x, origin_y)
    x1, y1 = transform_box_point(rect.x1, rect.y1, w, h, px, py, orient, origin_x, origin_y)
    return Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def transform_box_polygon(
    points: tuple[tuple[float, float], ...],
    w: float,
    h: float,
    px: float,
    py: float,
    orient: str,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> list[tuple[float, float]]:
    """Transform macro-local polygon vertices into placed chip coordinates."""
    return [
        transform_box_point(x, y, w, h, px, py, orient, origin_x, origin_y)
        for x, y in points
    ]


def transform_local_point(x: float, y: float, px: float, py: float, orient: str) -> tuple[float, float]:
    """Transform a coordinate-origin point around (px, py) by DEF orientation."""
    o = (orient or "N").upper()
    if o == "N":
        return (px + x, py + y)
    if o == "FN":
        return (px - x, py + y)
    if o == "S":
        return (px - x, py - y)
    if o == "FS":
        return (px + x, py - y)
    if o == "W":
        return (px - y, py + x)
    if o == "E":
        return (px + y, py - x)
    if o == "FE":
        return (px + y, py + x)
    if o == "FW":
        return (px - y, py - x)
    return (px + x, py + y)


def transform_local_rect(
    rect: Rect, px: float, py: float, orient: str
) -> Rect:
    """Transform a coordinate-origin rectangle (e.g. DEF pin LAYER rect) around (px, py)."""
    x0, y0 = transform_local_point(rect.x0, rect.y0, px, py, orient)
    x1, y1 = transform_local_point(rect.x1, rect.y1, px, py, orient)
    return Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def normalize_die_polygon(poly: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Expand 2-point DIEAREA box into 4 corners; return polygon unchanged otherwise."""
    if len(poly) == 2:
        (x0, y0), (x1, y1) = poly
        lx, rx = min(x0, x1), max(x0, x1)
        by, ty = min(y0, y1), max(y0, y1)
        return [(lx, by), (rx, by), (rx, ty), (lx, ty)]
    return list(poly)


def polygon_bbox(poly: list[tuple[int, int]]) -> Optional[Rect]:
    """Return axis-aligned bounding box of a polygon."""
    if not poly:
        return None
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return Rect(min(xs), min(ys), max(xs), max(ys))


def polygon_area(poly: list[tuple[int, int]]) -> float:
    """Compute unsigned area of a simple polygon via the shoelace formula."""
    pts = normalize_die_polygon(poly)
    n = len(pts)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def _point_on_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float, tol: float = 1e-6
) -> bool:
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    seg_len = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    if seg_len == 0:
        return abs(px - ax) <= tol and abs(py - ay) <= tol
    if abs(cross) / seg_len > tol:
        return False
    dot = (px - ax) * (bx - ax) + (py - ay) * (by - ay)
    return -tol * seg_len <= dot <= seg_len * seg_len + tol * seg_len


def point_in_polygon(
    x: float, y: float, poly: list[tuple[int, int]], tol: float = 1e-3
) -> bool:
    """Return True if point (x, y) is inside or on the boundary of poly."""
    pts = normalize_die_polygon(poly)
    n = len(pts)
    if n < 3:
        return False
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        if _point_on_segment(x, y, ax, ay, bx, by, tol=tol):
            return True
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y):
            x_int = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_int:
                inside = not inside
        j = i
    return inside


def rect_in_polygon(
    rect: Rect, poly: list[tuple[int, int]], tol: float = 1e-3
) -> bool:
    """Return True if an axis-aligned rectangle lies completely inside/on poly."""
    pts = normalize_die_polygon(poly)
    n = len(pts)
    if n < 3:
        return False
    corners = [
        (rect.x0, rect.y0),
        (rect.x1, rect.y0),
        (rect.x1, rect.y1),
        (rect.x0, rect.y1),
        rect.center,
    ]
    if not all(point_in_polygon(cx, cy, pts, tol=tol) for cx, cy in corners):
        return False
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        if ax == bx:
            if rect.x0 + tol < ax < rect.x1 - tol:
                sy0, sy1 = min(ay, by), max(ay, by)
                if min(sy1, rect.y1) - max(sy0, rect.y0) > tol:
                    return False
        elif ay == by:
            if rect.y0 + tol < ay < rect.y1 - tol:
                sx0, sx1 = min(ax, bx), max(ax, bx)
                if min(sx1, rect.x1) - max(sx0, rect.x0) > tol:
                    return False
        else:
            sx0, sx1 = min(ax, bx), max(ax, bx)
            sy0, sy1 = min(ay, by), max(ay, by)
            if sx1 > rect.x0 + tol and sx0 < rect.x1 - tol and sy1 > rect.y0 + tol and sy0 < rect.y1 - tol:
                for frac in (0.25, 0.5, 0.75):
                    mx = ax + (bx - ax) * frac
                    my = ay + (by - ay) * frac
                    if rect.x0 + tol < mx < rect.x1 - tol and rect.y0 + tol < my < rect.y1 - tol:
                        return False
    return True


def nearest_die_edge(
    pt: tuple[float, float], poly: list[tuple[int, int]]
) -> tuple[str, float]:
    """Return ('top'|'bottom'|'left'|'right', distance) for nearest edge of die polygon."""
    pts = normalize_die_polygon(poly)
    if len(pts) < 2:
        return ("top", 0.0)
    px, py = pt
    signed = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        signed += x1 * y2 - x2 * y1
    ccw = signed >= 0

    best_dist = float("inf")
    best_side = "top"
    for i in range(len(pts)):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % len(pts)]
        dx, dy = bx - ax, by - ay
        seg_len2 = dx * dx + dy * dy
        if seg_len2 == 0:
            continue
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len2))
        proj_x = ax + t * dx
        proj_y = ay + t * dy
        dist = ((px - proj_x) ** 2 + (py - proj_y) ** 2) ** 0.5
        if dist < best_dist:
            best_dist = dist
            nx = dy if ccw else -dy
            ny = -dx if ccw else dx
            if abs(nx) >= abs(ny):
                best_side = "right" if nx >= 0 else "left"
            else:
                best_side = "top" if ny >= 0 else "bottom"
    return (best_side, best_dist)

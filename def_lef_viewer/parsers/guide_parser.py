"""Streaming parser for OpenROAD/ISPD global routing .guide / .route_guide files."""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence, Union


def _iter_guide_rects(
    path: Path, max_nets: int
) -> Iterator[tuple[str, float, float, float, float, str]]:
    """Stream ``(net_name, x0, y0, x1, y1, layer)`` tuples from plain or .gz guide files."""
    if max_nets <= 0:
        return

    opener = gzip.open if path.suffix.lower() == ".gz" else open
    net_name: Optional[str] = None
    in_block = False
    net_count = 0

    with opener(path, "rt", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue

            if not in_block:
                if line == "(":
                    if net_count >= max_nets:
                        return
                    in_block = True
                    net_count += 1
                    if net_name is None:
                        net_name = f"net_{net_count}"
                else:
                    if net_count >= max_nets:
                        return
                    net_name = line
                continue

            if line == ")":
                in_block = False
                net_name = None
                if net_count >= max_nets:
                    return
                continue

            parts = line.split()
            if len(parts) < 5:
                continue
            try:
                x0 = float(parts[0])
                y0 = float(parts[1])
                x1 = float(parts[2])
                y1 = float(parts[3])
            except ValueError:
                continue
            if x0 > x1:
                x0, x1 = x1, x0
            if y0 > y1:
                y0, y1 = y1, y0
            yield (net_name or "", x0, y0, x1, y1, parts[4])


def _count_guide_nets(path: Path, max_nets: int) -> int:
    """Count nets seen (used only if we need exact count with empty blocks)."""
    if max_nets <= 0:
        return 0
    opener = gzip.open if path.suffix.lower() == ".gz" else open
    in_block = False
    net_count = 0
    with opener(path, "rt", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if not in_block:
                if line == "(":
                    if net_count >= max_nets:
                        break
                    in_block = True
                    net_count += 1
            elif line == ")":
                in_block = False
                if net_count >= max_nets:
                    break
    return net_count


def _scan_bounds(path: Path, max_nets: int) -> tuple[Optional[list[float]], int]:
    """First streaming pass to compute bounding box of all guide rectangles."""
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    has_rect = False
    seen_nets: set[str] = set()

    for net_name, x0, y0, x1, y1, _layer in _iter_guide_rects(path, max_nets):
        has_rect = True
        seen_nets.add(net_name)
        if x0 < min_x:
            min_x = x0
        if y0 < min_y:
            min_y = y0
        if x1 > max_x:
            max_x = x1
        if y1 > max_y:
            max_y = y1

    if not has_rect:
        return None, len(seen_nets)
    return [min_x, min_y, max_x, max_y], len(seen_nets)


def parse_route_guide(
    path: Union[str, Path],
    bounds: Optional[Sequence[float]] = None,
    nx: int = 32,
    ny: int = 32,
    max_nets: int = 50000,
) -> dict[str, Any]:
    """Stream an OpenROAD/ISPD ``.guide`` or ``.guide.gz`` file into a 2D congestion grid.

    Returns a JSON-friendly dictionary with keys:
    ``nx``, ``ny``, ``bounds``, ``counts``, ``max_count``, ``net_count``, ``rect_count``, ``layers``.
    """
    p = Path(path)
    grid_nx = max(1, int(nx))
    grid_ny = max(1, int(ny))
    counts: list[list[int]] = [[0] * grid_nx for _ in range(grid_ny)]

    if max_nets <= 0:
        return {
            "bounds": list(bounds) if bounds is not None else None,
            "counts": counts,
            "layers": [],
            "max_count": 0,
            "net_count": 0,
            "nx": grid_nx,
            "ny": grid_ny,
            "rect_count": 0,
        }

    resolved_bounds: Optional[list[float]]
    if bounds is not None:
        bx0, by0, bx1, by1 = (float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3]))
        if bx0 > bx1:
            bx0, bx1 = bx1, bx0
        if by0 > by1:
            by0, by1 = by1, by0
        resolved_bounds = [bx0, by0, bx1, by1]
    else:
        resolved_bounds, _ = _scan_bounds(p, max_nets)

    if resolved_bounds is None:
        net_count = _count_guide_nets(p, max_nets)
        return {
            "bounds": None,
            "counts": counts,
            "layers": [],
            "max_count": 0,
            "net_count": net_count,
            "nx": grid_nx,
            "ny": grid_ny,
            "rect_count": 0,
        }

    bx0, by0, bx1, by1 = resolved_bounds
    span_x = bx1 - bx0
    span_y = by1 - by0
    inv_cw = (grid_nx / span_x) if span_x > 0.0 else 0.0
    inv_ch = (grid_ny / span_y) if span_y > 0.0 else 0.0

    layers_seen: set[str] = set()
    net_count = 0
    rect_count = 0
    max_count = 0
    last_net: Optional[str] = None
    in_block = False

    opener = gzip.open if p.suffix.lower() == ".gz" else open
    with opener(p, "rt", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue

            if not in_block:
                if line == "(":
                    if net_count >= max_nets:
                        break
                    in_block = True
                    net_count += 1
                    if last_net is None:
                        last_net = f"net_{net_count}"
                else:
                    if net_count >= max_nets:
                        break
                    last_net = line
                continue

            if line == ")":
                in_block = False
                last_net = None
                if net_count >= max_nets:
                    break
                continue

            parts = line.split()
            if len(parts) < 5:
                continue
            try:
                x0 = float(parts[0])
                y0 = float(parts[1])
                x1 = float(parts[2])
                y1 = float(parts[3])
            except ValueError:
                continue
            if x0 > x1:
                x0, x1 = x1, x0
            if y0 > y1:
                y0, y1 = y1, y0

            layer = parts[4]
            layers_seen.add(layer)
            rect_count += 1

            if x1 < bx0 or x0 > bx1 or y1 < by0 or y0 > by1:
                continue

            if span_x > 0.0:
                ix0 = int((x0 - bx0) * inv_cw)
                ix1 = int(((x1 - bx0) * inv_cw) - 1e-9) if x1 > x0 else ix0
                if ix0 < 0:
                    ix0 = 0
                elif ix0 >= grid_nx:
                    ix0 = grid_nx - 1
                if ix1 < ix0:
                    ix1 = ix0
                elif ix1 >= grid_nx:
                    ix1 = grid_nx - 1
            else:
                ix0 = ix1 = 0

            if span_y > 0.0:
                iy0 = int((y0 - by0) * inv_ch)
                iy1 = int(((y1 - by0) * inv_ch) - 1e-9) if y1 > y0 else iy0
                if iy0 < 0:
                    iy0 = 0
                elif iy0 >= grid_ny:
                    iy0 = grid_ny - 1
                if iy1 < iy0:
                    iy1 = iy0
                elif iy1 >= grid_ny:
                    iy1 = grid_ny - 1
            else:
                iy0 = iy1 = 0

            for iy in range(iy0, iy1 + 1):
                row = counts[iy]
                for ix in range(ix0, ix1 + 1):
                    val = row[ix] + 1
                    row[ix] = val
                    if val > max_count:
                        max_count = val

    return {
        "bounds": resolved_bounds,
        "counts": counts,
        "layers": sorted(layers_seen),
        "max_count": max_count,
        "net_count": net_count,
        "nx": grid_nx,
        "ny": grid_ny,
        "rect_count": rect_count,
    }

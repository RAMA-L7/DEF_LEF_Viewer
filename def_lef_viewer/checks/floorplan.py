"""Physical design QA checks and floorplan utilization metrics."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]

from def_lef_viewer.model import (
    Component,
    DefData,
    MacroDef,
    Rect,
    component_bbox,
    is_stdcell,
    nearest_die_edge,
    point_in_polygon,
    polygon_area,
    rect_in_polygon,
)

_SEVERITY_RANK: dict[str, int] = {"ERROR": 0, "WARNING": 1, "INFO": 2}
_OVERLAP_SUMMARY_THRESHOLD = 20
_OVERLAP_SAMPLE_LIMIT = 5


@dataclass(frozen=True)
class Issue:
    """Single automated floorplan QA finding."""

    code: str  # OVERLAP | STDCELL_OVERLAP | HALO_VIOLATION | BLOCKAGE_VIOLATION | OUT_OF_DIE | PIN_OUT_OF_DIE | UNPLACED_COMP | UNPLACED_PIN | MISSING_LEF
    severity: str  # ERROR | WARNING | INFO
    message: str
    entities: tuple[str, ...] = ()
    rect: Optional[Rect] = None
    rects: tuple[Rect, ...] = ()


@dataclass
class FloorplanMetrics:
    """Summary floorplan statistics in physical units and counts."""

    design: Optional[str]
    units_dbu_per_um: int
    die_area_um2: float
    die_area_mm2: float
    total_components: int
    macro_count: int
    stdcell_count: int
    placed_count: int
    fixed_count: int
    unplaced_count: int
    cover_count: int
    macro_area_um2: float
    macro_utilization_pct: float
    stdcell_area_um2: float
    stdcell_utilization_pct: float
    total_pins: int
    placed_pins: int
    unplaced_pins: int
    pins_by_direction: dict[str, int] = field(default_factory=dict)
    pins_by_side: dict[str, int] = field(default_factory=dict)
    pins_by_layer: dict[str, int] = field(default_factory=dict)
    row_count: int = 0
    blockage_count: int = 0
    region_count: int = 0
    net_count: int = 0
    specialnet_count: int = 0


@dataclass
class FloorplanReport:
    """Combined QA issues and summary metrics."""

    metrics: FloorplanMetrics
    issues: list[Issue] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for iss in self.issues if iss.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        return sum(1 for iss in self.issues if iss.severity == "WARNING")

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to a deterministic, JSON-friendly dictionary."""
        metrics_dict = asdict(self.metrics)
        for key in ("pins_by_direction", "pins_by_side", "pins_by_layer"):
            if isinstance(metrics_dict.get(key), dict):
                metrics_dict[key] = dict(sorted(metrics_dict[key].items()))
        return {
            "metrics": dict(sorted(metrics_dict.items())),
            "summary": {
                "errors": self.error_count,
                "total_issues": len(self.issues),
                "warnings": self.warning_count,
            },
            "issues": [
                {
                    "code": iss.code,
                    "entities": list(iss.entities),
                    "message": iss.message,
                    "rect_dbu": (
                        [iss.rect.x0, iss.rect.y0, iss.rect.x1, iss.rect.y1]
                        if iss.rect
                        else None
                    ),
                    "rects_dbu": [
                        [r.x0, r.y0, r.x1, r.y1] for r in iss.rects
                    ],
                    "severity": iss.severity,
                }
                for iss in self.issues
            ],
        }


def compute_metrics(def_data: DefData, macros: dict[str, MacroDef]) -> FloorplanMetrics:
    """Compute area, macro/stdcell utilization, and pin/component breakdowns."""
    units = max(def_data.units, 1)
    die_area_dbu2 = polygon_area(def_data.die_polygon)
    die_area_um2 = die_area_dbu2 / (units * units)
    die_area_mm2 = die_area_um2 / 1_000_000.0

    status_counts = Counter(c.status for c in def_data.components)
    macro_area_dbu2 = 0.0
    stdcell_area_dbu2 = 0.0
    macro_count = 0
    stdcell_count = 0

    for comp in def_data.components:
        std = is_stdcell(comp, macros)
        if std:
            stdcell_count += 1
        else:
            macro_count += 1
        bbox = component_bbox(comp, macros, units)
        if bbox is not None:
            if std:
                stdcell_area_dbu2 += bbox.area
            else:
                macro_area_dbu2 += bbox.area

    macro_area_um2 = macro_area_dbu2 / (units * units)
    stdcell_area_um2 = stdcell_area_dbu2 / (units * units)
    macro_util_pct = (macro_area_um2 / die_area_um2 * 100.0) if die_area_um2 > 0.0 else 0.0
    stdcell_util_pct = (stdcell_area_um2 / die_area_um2 * 100.0) if die_area_um2 > 0.0 else 0.0

    dir_counts: Counter[str] = Counter()
    side_counts: Counter[str] = Counter()
    layer_counts: Counter[str] = Counter()
    placed_pins = 0
    unplaced_pins = 0

    for pin in def_data.pins:
        dir_counts[(pin.direction or "UNKNOWN").upper()] += 1
        for lr in pin.layer_rects:
            layer_counts[lr.layer] += 1
        for lp in pin.layer_polygons:
            layer_counts[lp.layer] += 1
        if pin.x is not None and pin.y is not None and pin.status != "UNPLACED":
            placed_pins += 1
            if def_data.die_polygon:
                side, _ = nearest_die_edge((pin.x, pin.y), def_data.die_polygon)
                side_counts[side] += 1
        else:
            unplaced_pins += 1

    return FloorplanMetrics(
        design=def_data.design,
        units_dbu_per_um=units,
        die_area_um2=round(die_area_um2, 4),
        die_area_mm2=round(die_area_mm2, 6),
        total_components=len(def_data.components),
        macro_count=macro_count,
        stdcell_count=stdcell_count,
        placed_count=status_counts.get("PLACED", 0),
        fixed_count=status_counts.get("FIXED", 0),
        unplaced_count=status_counts.get("UNPLACED", 0),
        cover_count=status_counts.get("COVER", 0),
        macro_area_um2=round(macro_area_um2, 4),
        macro_utilization_pct=round(macro_util_pct, 2),
        stdcell_area_um2=round(stdcell_area_um2, 4),
        stdcell_utilization_pct=round(stdcell_util_pct, 2),
        total_pins=len(def_data.pins),
        placed_pins=placed_pins,
        unplaced_pins=unplaced_pins,
        pins_by_direction=dict(sorted(dir_counts.items())),
        pins_by_side=dict(sorted(side_counts.items())),
        pins_by_layer=dict(sorted(layer_counts.items())),
        row_count=len(def_data.rows),
        blockage_count=len(def_data.blockages),
        region_count=len(def_data.regions),
        net_count=len(def_data.nets),
        specialnet_count=len(def_data.specialnets),
    )


def _sorted_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def _issue_sort_key(iss: Issue) -> tuple[int, str, tuple[str, ...], str]:
    return (_SEVERITY_RANK.get(iss.severity, 99), iss.code, tuple(iss.entities), iss.message)


def _emit_overlap_group(
    issues: list[Issue],
    count: int,
    records: list[tuple[tuple[str, str], Rect]],
    *,
    code: str,
    severity: str,
    single_label: str,
    summary_label: str,
    units: int,
) -> None:
    """Emit individual overlap issues when <= threshold, or a single summary."""
    if count == 0:
        return
    if count <= _OVERLAP_SUMMARY_THRESHOLD:
        for (a, b), ov in records:
            issues.append(
                Issue(
                    code=code,
                    severity=severity,
                    message=(
                        f"{single_label} '{a}' and '{b}' "
                        f"({ov.width / units:.3f} x {ov.height / units:.3f} um)."
                    ),
                    entities=(a, b),
                    rect=ov,
                    rects=(ov,),
                )
            )
    else:
        samples = records[:_OVERLAP_SAMPLE_LIMIT]
        sample_entities = tuple(
            sorted({name for pair, _ in samples for name in pair})[:10]
        )
        sample_rects = tuple(ov for _, ov in samples)
        issues.append(
            Issue(
                code=code,
                severity=severity,
                message=(
                    f"{count} {summary_label} detected "
                    f"(showing up to {_OVERLAP_SAMPLE_LIMIT} samples)."
                ),
                entities=sample_entities,
                rect=sample_rects[0] if sample_rects else None,
                rects=sample_rects,
            )
        )


def run_checks(def_data: DefData, macros: dict[str, MacroDef]) -> list[Issue]:
    """Run automated floorplan QA checks in O(N log N) using vectorized sweep-line pruning."""
    issues: list[Issue] = []
    units = max(def_data.units, 1)

    # 1. Missing LEF definitions (grouped by cell name)
    missing_by_cell: dict[str, list[str]] = {}
    for comp in def_data.components:
        if comp.cell not in macros:
            missing_by_cell.setdefault(comp.cell, []).append(comp.inst)
    for cell, insts in sorted(missing_by_cell.items()):
        sorted_insts = sorted(insts)
        issues.append(
            Issue(
                code="MISSING_LEF",
                severity="WARNING",
                message=f"LEF definition missing for macro '{cell}' ({len(sorted_insts)} instance(s)); using 10x10 um fallback.",
                entities=tuple(sorted_insts[:10]),
            )
        )

    # 2. Unplaced components + build placed list for geometric checks
    placed_boxes: list[tuple[Component, Rect, Optional[Rect], bool]] = []
    for comp in def_data.components:
        bbox = component_bbox(comp, macros, units)
        if bbox is None:
            issues.append(
                Issue(
                    code="UNPLACED_COMP",
                    severity="WARNING",
                    message=f"Component '{comp.inst}' ({comp.cell}) is UNPLACED.",
                    entities=(comp.inst,),
                )
            )
            continue
        halo_rect = bbox.expanded(*comp.halo) if comp.halo else None
        placed_boxes.append((comp, bbox, halo_rect, is_stdcell(comp, macros)))

        # 3. Component outside rectilinear DIEAREA
        if def_data.die_polygon and not rect_in_polygon(bbox, def_data.die_polygon, tol=1.0):
            issues.append(
                Issue(
                    code="OUT_OF_DIE",
                    severity="ERROR",
                    message=f"Component '{comp.inst}' ({comp.cell}) extends outside DIEAREA.",
                    entities=(comp.inst,),
                    rect=bbox,
                )
            )

    # Sort deterministically by bounding box coordinates and instance name
    sorted_boxes = sorted(
        placed_boxes,
        key=lambda item: (item[1].x0, item[1].y0, item[1].x1, item[1].y1, item[0].inst),
    )
    n_placed = len(sorted_boxes)

    # Prepare numpy arrays when available for vectorized sweep-line pruning
    if np is not None and n_placed > 0:
        arr_x0 = np.fromiter((item[1].x0 for item in sorted_boxes), dtype=np.float64, count=n_placed)
        arr_y0 = np.fromiter((item[1].y0 for item in sorted_boxes), dtype=np.float64, count=n_placed)
        arr_x1 = np.fromiter((item[1].x1 for item in sorted_boxes), dtype=np.float64, count=n_placed)
        arr_y1 = np.fromiter((item[1].y1 for item in sorted_boxes), dtype=np.float64, count=n_placed)
        arr_std = np.fromiter((item[3] for item in sorted_boxes), dtype=np.bool_, count=n_placed)
        overlap_end = np.searchsorted(arr_x0, arr_x1, side="left")
    else:
        arr_x0 = arr_y0 = arr_x1 = arr_y1 = arr_std = overlap_end = None

    # 4. Sweep-line component-to-component overlaps (O(N log N + K), low memory)
    std_overlap_count = 0
    std_overlap_records: list[tuple[tuple[str, str], Rect]] = []
    macro_std_overlap_count = 0
    macro_std_overlap_records: list[tuple[tuple[str, str], Rect]] = []

    def _record_overlap(idx_a: int, idx_b: int) -> None:
        nonlocal std_overlap_count, macro_std_overlap_count
        ca, ba, _, std_a = sorted_boxes[idx_a]
        cb, bb, _, std_b = sorted_boxes[idx_b]
        ov = ba.overlap_rect(bb)
        if ov is None:
            return
        pair = _sorted_pair(ca.inst, cb.inst)
        if std_a and std_b:
            std_overlap_count += 1
            if len(std_overlap_records) <= _OVERLAP_SUMMARY_THRESHOLD:
                std_overlap_records.append((pair, ov))
        elif std_a or std_b:
            macro_std_overlap_count += 1
            if len(macro_std_overlap_records) <= _OVERLAP_SUMMARY_THRESHOLD:
                macro_std_overlap_records.append((pair, ov))
        else:
            issues.append(
                Issue(
                    code="OVERLAP",
                    severity="ERROR",
                    message=(
                        f"Overlap between '{pair[0]}' and '{pair[1]}' "
                        f"({ov.width / units:.3f} x {ov.height / units:.3f} um)."
                    ),
                    entities=pair,
                    rect=ov,
                    rects=(ov,),
                )
            )

    if np is not None and n_placed > 0:
        for i in range(n_placed):
            s = i + 1
            e = int(overlap_end[i])
            if e <= s:
                continue
            hit_mask = (
                (arr_x1[s:e] > arr_x0[i])
                & (arr_y0[s:e] < arr_y1[i])
                & (arr_y1[s:e] > arr_y0[i])
            )
            if not np.any(hit_mask):
                continue
            rel_hits = np.nonzero(hit_mask)[0]
            if arr_std[i]:
                hit_indices = rel_hits + s
                std_hits = hit_indices[arr_std[hit_indices]]
                if std_hits.size > 0:
                    if std_overlap_count > _OVERLAP_SUMMARY_THRESHOLD:
                        std_overlap_count += int(std_hits.size)
                    else:
                        for j in std_hits.tolist():
                            _record_overlap(i, j)
                macro_hits = hit_indices[~arr_std[hit_indices]]
                if macro_hits.size > 0:
                    if macro_std_overlap_count > _OVERLAP_SUMMARY_THRESHOLD:
                        macro_std_overlap_count += int(macro_hits.size)
                    else:
                        for j in macro_hits.tolist():
                            _record_overlap(i, j)
            else:
                for rel_j in rel_hits.tolist():
                    _record_overlap(i, s + rel_j)
    else:
        for i, (_, ba, _, _) in enumerate(sorted_boxes):
            for j in range(i + 1, n_placed):
                _, bb, _, _ = sorted_boxes[j]
                if bb.x0 >= ba.x1:
                    break
                _record_overlap(i, j)

    _emit_overlap_group(
        issues,
        std_overlap_count,
        std_overlap_records,
        code="STDCELL_OVERLAP",
        severity="WARNING",
        single_label="Standard-cell overlap between",
        summary_label="standard-cell overlaps",
        units=units,
    )
    _emit_overlap_group(
        issues,
        macro_std_overlap_count,
        macro_std_overlap_records,
        code="OVERLAP",
        severity="ERROR",
        single_label="Overlap between",
        summary_label="macro-to-standard-cell overlaps",
        units=units,
    )

    # 5. Sweep-line halo violations
    if any(item[2] is not None for item in sorted_boxes):
        for idx_h, (comp_h, body_h, halo_h, _) in enumerate(sorted_boxes):
            if halo_h is None:
                continue
            if np is not None and n_placed > 0:
                hi = int(np.searchsorted(arr_x0, halo_h.x1, side="left"))
                if hi <= 0:
                    continue
                hit_mask = (
                    (arr_x1[:hi] > halo_h.x0)
                    & (arr_y0[:hi] < halo_h.y1)
                    & (arr_y1[:hi] > halo_h.y0)
                )
                for idx_o in np.nonzero(hit_mask)[0].tolist():
                    if idx_o == idx_h:
                        continue
                    comp_o, body_o, _, _ = sorted_boxes[idx_o]
                    if body_h.overlap_rect(body_o) is not None:
                        continue
                    ov = halo_h.overlap_rect(body_o)
                    if ov is not None:
                        issues.append(
                            Issue(
                                code="HALO_VIOLATION",
                                severity="WARNING" if comp_h.halo_soft else "ERROR",
                                message=(
                                    f"'{comp_o.inst}' intrudes into HALO of '{comp_h.inst}' "
                                    f"({ov.width / units:.3f} x {ov.height / units:.3f} um)."
                                ),
                                entities=(comp_h.inst, comp_o.inst),
                                rect=ov,
                            )
                        )
            else:
                for idx_o, (comp_o, body_o, _, _) in enumerate(sorted_boxes):
                    if idx_o == idx_h:
                        continue
                    if body_o.x0 >= halo_h.x1:
                        break
                    if body_o.x1 <= halo_h.x0:
                        continue
                    ov = halo_h.overlap_rect(body_o)
                    if ov is not None and body_h.overlap_rect(body_o) is None:
                        issues.append(
                            Issue(
                                code="HALO_VIOLATION",
                                severity="WARNING" if comp_h.halo_soft else "ERROR",
                                message=(
                                    f"'{comp_o.inst}' intrudes into HALO of '{comp_h.inst}' "
                                    f"({ov.width / units:.3f} x {ov.height / units:.3f} um)."
                                ),
                                entities=(comp_h.inst, comp_o.inst),
                                rect=ov,
                            )
                        )

    # 6. Sweep-line placement blockage violations
    place_blockages = [
        (blk, rect)
        for blk in def_data.blockages
        if blk.kind == "PLACEMENT" and blk.partial is None
        for rect in blk.rects
    ]
    if place_blockages and sorted_boxes:
        place_blockages.sort(
            key=lambda item: (
                item[1].x0,
                item[1].y0,
                item[1].x1,
                item[1].y1,
                item[0].component or "",
                1 if item[0].soft else 0,
            )
        )
        n_blk = len(place_blockages)
        if np is not None:
            blk_x0 = np.fromiter((item[1].x0 for item in place_blockages), dtype=np.float64, count=n_blk)
            blk_y0 = np.fromiter((item[1].y0 for item in place_blockages), dtype=np.float64, count=n_blk)
            blk_x1 = np.fromiter((item[1].x1 for item in place_blockages), dtype=np.float64, count=n_blk)
            blk_y1 = np.fromiter((item[1].y1 for item in place_blockages), dtype=np.float64, count=n_blk)
            for comp, body, _, _ in sorted_boxes:
                hi = int(np.searchsorted(blk_x0, body.x1, side="left"))
                if hi <= 0:
                    continue
                hit_mask = (
                    (blk_x1[:hi] > body.x0)
                    & (blk_y0[:hi] < body.y1)
                    & (blk_y1[:hi] > body.y0)
                )
                for k in np.nonzero(hit_mask)[0].tolist():
                    blk, b_rect = place_blockages[k]
                    if blk.component and blk.component == comp.inst:
                        continue
                    ov = body.overlap_rect(b_rect)
                    if ov is not None:
                        issues.append(
                            Issue(
                                code="BLOCKAGE_VIOLATION",
                                severity="WARNING" if blk.soft else "ERROR",
                                message=(
                                    f"Component '{comp.inst}' violates placement blockage "
                                    f"({ov.width / units:.3f} x {ov.height / units:.3f} um)."
                                ),
                                entities=(comp.inst,),
                                rect=ov,
                            )
                        )
        else:
            for comp, body, _, _ in sorted_boxes:
                for blk, b_rect in place_blockages:
                    if b_rect.x0 >= body.x1:
                        break
                    if b_rect.x1 <= body.x0:
                        continue
                    if blk.component and blk.component == comp.inst:
                        continue
                    ov = body.overlap_rect(b_rect)
                    if ov is not None:
                        issues.append(
                            Issue(
                                code="BLOCKAGE_VIOLATION",
                                severity="WARNING" if blk.soft else "ERROR",
                                message=(
                                    f"Component '{comp.inst}' violates placement blockage "
                                    f"({ov.width / units:.3f} x {ov.height / units:.3f} um)."
                                ),
                                entities=(comp.inst,),
                                rect=ov,
                            )
                        )

    # 7. Pin checks: unplaced & out-of-die
    for pin in def_data.pins:
        if pin.x is None or pin.y is None or pin.status == "UNPLACED":
            issues.append(
                Issue(
                    code="UNPLACED_PIN",
                    severity="WARNING",
                    message=f"Pin '{pin.name}' is UNPLACED.",
                    entities=(pin.name,),
                )
            )
            continue
        if def_data.die_polygon and not point_in_polygon(pin.x, pin.y, def_data.die_polygon, tol=1.0):
            issues.append(
                Issue(
                    code="PIN_OUT_OF_DIE",
                    severity="ERROR",
                    message=f"Pin '{pin.name}' at ({pin.x}, {pin.y}) lies outside DIEAREA.",
                    entities=(pin.name,),
                    rect=Rect(pin.x, pin.y, pin.x, pin.y),
                )
            )

    issues.sort(key=_issue_sort_key)
    return issues


def analyze_floorplan(def_data: DefData, macros: dict[str, MacroDef]) -> FloorplanReport:
    """Compute metrics and run all automated QA checks."""
    return FloorplanReport(
        metrics=compute_metrics(def_data, macros),
        issues=run_checks(def_data, macros),
    )

"""Floorplan diff engine comparing two DEF/LEF snapshots."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

from def_lef_viewer.checks.floorplan import FloorplanMetrics, compute_metrics
from def_lef_viewer.model import DefData, MacroDef, is_stdcell

_COORD_TOL_UM = 1e-9


@dataclass(frozen=True)
class ComponentMove:
    """Position or orientation change for a non-CORE component (macro/block)."""

    inst: str
    cell: str
    before_status: str
    after_status: str
    before_x_um: Optional[float]
    before_y_um: Optional[float]
    after_x_um: Optional[float]
    after_y_um: Optional[float]
    before_orient: str
    after_orient: str
    dx_um: Optional[float]
    dy_um: Optional[float]
    dist_um: Optional[float]
    orient_changed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "after_orient": self.after_orient,
            "after_status": self.after_status,
            "after_x_um": round(self.after_x_um, 6) if self.after_x_um is not None else None,
            "after_y_um": round(self.after_y_um, 6) if self.after_y_um is not None else None,
            "before_orient": self.before_orient,
            "before_status": self.before_status,
            "before_x_um": round(self.before_x_um, 6) if self.before_x_um is not None else None,
            "before_y_um": round(self.before_y_um, 6) if self.before_y_um is not None else None,
            "cell": self.cell,
            "dist_um": round(self.dist_um, 6) if self.dist_um is not None else None,
            "dx_um": round(self.dx_um, 6) if self.dx_um is not None else None,
            "dy_um": round(self.dy_um, 6) if self.dy_um is not None else None,
            "inst": self.inst,
            "orient_changed": self.orient_changed,
        }


@dataclass(frozen=True)
class PinMove:
    """Position or orientation change for a top-level I/O pin."""

    name: str
    before_status: Optional[str]
    after_status: Optional[str]
    before_x_um: Optional[float]
    before_y_um: Optional[float]
    after_x_um: Optional[float]
    after_y_um: Optional[float]
    before_orient: str
    after_orient: str
    dx_um: Optional[float]
    dy_um: Optional[float]
    dist_um: Optional[float]
    orient_changed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "after_orient": self.after_orient,
            "after_status": self.after_status,
            "after_x_um": round(self.after_x_um, 6) if self.after_x_um is not None else None,
            "after_y_um": round(self.after_y_um, 6) if self.after_y_um is not None else None,
            "before_orient": self.before_orient,
            "before_status": self.before_status,
            "before_x_um": round(self.before_x_um, 6) if self.before_x_um is not None else None,
            "before_y_um": round(self.before_y_um, 6) if self.before_y_um is not None else None,
            "dist_um": round(self.dist_um, 6) if self.dist_um is not None else None,
            "dx_um": round(self.dx_um, 6) if self.dx_um is not None else None,
            "dy_um": round(self.dy_um, 6) if self.dy_um is not None else None,
            "name": self.name,
            "orient_changed": self.orient_changed,
        }


@dataclass
class FloorplanDiff:
    """Structured diff between two floorplan snapshots."""

    before_design: Optional[str]
    after_design: Optional[str]
    before_metrics: FloorplanMetrics
    after_metrics: FloorplanMetrics
    moved_macros: list[ComponentMove] = field(default_factory=list)
    added_components: list[str] = field(default_factory=list)
    removed_components: list[str] = field(default_factory=list)
    moved_pins: list[PinMove] = field(default_factory=list)
    added_pins: list[str] = field(default_factory=list)
    removed_pins: list[str] = field(default_factory=list)
    stdcell_moved_count: int = 0
    macro_utilization_delta_pct: float = 0.0
    stdcell_utilization_delta_pct: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize diff to a deterministic, JSON-friendly dictionary."""
        return {
            "added_components": list(self.added_components),
            "added_pins": list(self.added_pins),
            "after_design": self.after_design,
            "before_design": self.before_design,
            "macro_utilization_delta_pct": self.macro_utilization_delta_pct,
            "moved_macros": [m.to_dict() for m in self.moved_macros],
            "moved_pins": [p.to_dict() for p in self.moved_pins],
            "removed_components": list(self.removed_components),
            "removed_pins": list(self.removed_pins),
            "stdcell_moved_count": self.stdcell_moved_count,
            "stdcell_utilization_delta_pct": self.stdcell_utilization_delta_pct,
            "summary": {
                "added_component_count": len(self.added_components),
                "added_pin_count": len(self.added_pins),
                "moved_macro_count": len(self.moved_macros),
                "moved_pin_count": len(self.moved_pins),
                "removed_component_count": len(self.removed_components),
                "removed_pin_count": len(self.removed_pins),
                "stdcell_moved_count": self.stdcell_moved_count,
            },
        }


def _coord_delta_um(
    bx: Optional[int],
    by: Optional[int],
    b_units: int,
    ax: Optional[int],
    ay: Optional[int],
    a_units: int,
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    bool,
]:
    bx_um = bx / b_units if bx is not None else None
    by_um = by / b_units if by is not None else None
    ax_um = ax / a_units if ax is not None else None
    ay_um = ay / a_units if ay is not None else None

    if bx_um is None or by_um is None or ax_um is None or ay_um is None:
        pos_changed = (bx_um is None) != (ax_um is None) or (by_um is None) != (ay_um is None)
        return bx_um, by_um, ax_um, ay_um, None, None, None, pos_changed

    if b_units == a_units:
        pos_changed = (bx != ax) or (by != ay)
    else:
        pos_changed = abs(ax_um - bx_um) > _COORD_TOL_UM or abs(ay_um - by_um) > _COORD_TOL_UM

    dx_um = ax_um - bx_um
    dy_um = ay_um - by_um
    dist_um = math.hypot(dx_um, dy_um)
    return bx_um, by_um, ax_um, ay_um, dx_um, dy_um, dist_um, pos_changed


def diff_floorplans(
    before_def: DefData,
    after_def: DefData,
    before_macros: dict[str, MacroDef],
    after_macros: dict[str, MacroDef] | None = None,
) -> FloorplanDiff:
    """Compare two DEF floorplans and return deterministic movement and utilization deltas.

    Standard-cell (``CLASS CORE``) movements are aggregated as a count only
    (``stdcell_moved_count``) to keep serialized output compact on large designs.
    """
    resolved_after_macros = before_macros if after_macros is None else after_macros
    before_metrics = compute_metrics(before_def, before_macros)
    after_metrics = compute_metrics(after_def, resolved_after_macros)

    b_units = max(before_def.units, 1)
    a_units = max(after_def.units, 1)

    before_comps = {c.inst: c for c in before_def.components}
    after_comps = {c.inst: c for c in after_def.components}

    before_comp_names = set(before_comps)
    after_comp_names = set(after_comps)

    added_components = sorted(after_comp_names - before_comp_names)
    removed_components = sorted(before_comp_names - after_comp_names)

    moved_macros: list[ComponentMove] = []
    stdcell_moved_count = 0

    for inst in sorted(before_comp_names & after_comp_names):
        b_comp = before_comps[inst]
        a_comp = after_comps[inst]

        b_orient = (b_comp.orient or "N").upper()
        a_orient = (a_comp.orient or "N").upper()
        orient_changed = b_orient != a_orient

        bx_um, by_um, ax_um, ay_um, dx_um, dy_um, dist_um, pos_changed = _coord_delta_um(
            b_comp.x, b_comp.y, b_units, a_comp.x, a_comp.y, a_units
        )
        if not pos_changed and not orient_changed:
            continue

        if is_stdcell(b_comp, before_macros) or is_stdcell(a_comp, resolved_after_macros):
            stdcell_moved_count += 1
        else:
            moved_macros.append(
                ComponentMove(
                    inst=inst,
                    cell=a_comp.cell,
                    before_status=b_comp.status,
                    after_status=a_comp.status,
                    before_x_um=bx_um,
                    before_y_um=by_um,
                    after_x_um=ax_um,
                    after_y_um=ay_um,
                    before_orient=b_orient,
                    after_orient=a_orient,
                    dx_um=dx_um,
                    dy_um=dy_um,
                    dist_um=dist_um,
                    orient_changed=orient_changed,
                )
            )

    before_pins = {p.name: p for p in before_def.pins}
    after_pins = {p.name: p for p in after_def.pins}

    before_pin_names = set(before_pins)
    after_pin_names = set(after_pins)

    added_pins = sorted(after_pin_names - before_pin_names)
    removed_pins = sorted(before_pin_names - after_pin_names)

    moved_pins: list[PinMove] = []
    for name in sorted(before_pin_names & after_pin_names):
        b_pin = before_pins[name]
        a_pin = after_pins[name]

        b_orient = (b_pin.orient or "N").upper()
        a_orient = (a_pin.orient or "N").upper()
        orient_changed = b_orient != a_orient

        bx_um, by_um, ax_um, ay_um, dx_um, dy_um, dist_um, pos_changed = _coord_delta_um(
            b_pin.x, b_pin.y, b_units, a_pin.x, a_pin.y, a_units
        )
        if not pos_changed and not orient_changed:
            continue

        moved_pins.append(
            PinMove(
                name=name,
                before_status=b_pin.status,
                after_status=a_pin.status,
                before_x_um=bx_um,
                before_y_um=by_um,
                after_x_um=ax_um,
                after_y_um=ay_um,
                before_orient=b_orient,
                after_orient=a_orient,
                dx_um=dx_um,
                dy_um=dy_um,
                dist_um=dist_um,
                orient_changed=orient_changed,
            )
        )

    macro_util_delta = round(
        after_metrics.macro_utilization_pct - before_metrics.macro_utilization_pct, 2
    )
    stdcell_util_delta = round(
        after_metrics.stdcell_utilization_pct - before_metrics.stdcell_utilization_pct, 2
    )

    return FloorplanDiff(
        before_design=before_def.design,
        after_design=after_def.design,
        before_metrics=before_metrics,
        after_metrics=after_metrics,
        moved_macros=moved_macros,
        added_components=added_components,
        removed_components=removed_components,
        moved_pins=moved_pins,
        added_pins=added_pins,
        removed_pins=removed_pins,
        stdcell_moved_count=stdcell_moved_count,
        macro_utilization_delta_pct=macro_util_delta,
        stdcell_utilization_delta_pct=stdcell_util_delta,
    )

"""Columnar NumPy storage and zero-dataclass streaming scanner for large DEF files."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import gzip
from pathlib import Path
import re
from typing import Union

import numpy as np

from def_lef_viewer.model import SWAPPED_ORIENTS, DefData, MacroDef

STATUS_UNPLACED = 0
STATUS_PLACED = 1
STATUS_FIXED = 2
STATUS_COVER = 3

STATUS_CODES: dict[str, int] = {
    "UNPLACED": STATUS_UNPLACED,
    "PLACED": STATUS_PLACED,
    "FIXED": STATUS_FIXED,
    "COVER": STATUS_COVER,
}

_PLACED_XY_RE = re.compile(
    r"\+\s*(?:PLACED|FIXED|COVER)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)",
    re.IGNORECASE,
)


@dataclass
class ColumnarComponents:
    """Structure-of-arrays representation of DEF components as contiguous NumPy columns."""

    x0: np.ndarray
    y0: np.ndarray
    x1: np.ndarray
    y1: np.ndarray
    is_stdcell: np.ndarray
    status_code: np.ndarray

    def __len__(self) -> int:
        return int(self.x0.shape[0])


def pack_components_columnar(
    def_data: DefData,
    macros: dict[str, MacroDef],
    *,
    fallback_um: tuple[float, float] = (10.0, 10.0),
    dtype: type[np.floating] | np.dtype = np.float64,
) -> ColumnarComponents:
    """Pack `def_data.components` into contiguous NumPy columns.

    Unplaced components (or components missing coordinates) receive `NaN`
    coordinates and `status_code == STATUS_UNPLACED` (0).
    """
    comps = def_data.components
    n = len(comps)
    units = float(max(def_data.units, 1))
    fb_w = fallback_um[0] * units
    fb_h = fallback_um[1] * units

    x0 = np.empty(n, dtype=dtype)
    y0 = np.empty(n, dtype=dtype)
    x1 = np.empty(n, dtype=dtype)
    y1 = np.empty(n, dtype=dtype)
    is_std = np.empty(n, dtype=np.bool_)
    status_code = np.empty(n, dtype=np.uint8)

    nan = np.nan
    swapped = SWAPPED_ORIENTS
    codes = STATUS_CODES

    for i, comp in enumerate(comps):
        m = macros.get(comp.cell)
        is_std[i] = m is not None and m.macro_class == "CORE"
        st = codes.get(comp.status.upper(), STATUS_UNPLACED) if comp.status else STATUS_UNPLACED
        status_code[i] = st

        if st == STATUS_UNPLACED or comp.x is None or comp.y is None:
            x0[i] = nan
            y0[i] = nan
            x1[i] = nan
            y1[i] = nan
            continue

        if m is not None:
            w = m.width_um * units
            h = m.height_um * units
        else:
            w = fb_w
            h = fb_h

        orient = comp.orient
        if orient and orient.upper() in swapped:
            w, h = h, w

        cx = comp.x
        cy = comp.y
        x0[i] = cx
        y0[i] = cy
        x1[i] = cx + w
        y1[i] = cy + h

    return ColumnarComponents(
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
        is_stdcell=is_std,
        status_code=status_code,
    )


def fast_scan_component_coords(
    def_path: Union[str, Path],
    *,
    dtype: type[np.floating] | np.dtype = np.float64,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Stream `COMPONENTS` from a plain or `.gz` DEF file into contiguous NumPy arrays.

    Returns `(xs, ys, total_count)` where `xs`/`ys` hold the coordinates of all
    placed/fixed/cover components (excluding UNPLACED) and `total_count` is the
    total number of component entries encountered in the `COMPONENTS` section.
    No Python `Component` dataclasses are allocated.
    """
    p = Path(def_path)
    opener = gzip.open if p.suffix.lower() == ".gz" else open

    xs_buf = array("d")
    ys_buf = array("d")
    total_count = 0

    in_components = False
    found_xy_for_current = False
    placed_match = _PLACED_XY_RE.search

    with opener(p, "rt", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue

            if not in_components:
                if line.startswith("COMPONENTS") and (
                    len(line) == 10 or line[10].isspace() or line[10] == ";"
                ):
                    in_components = True
                continue

            if line.startswith("END COMPONENTS"):
                break

            hash_idx = line.find("#")
            if hash_idx != -1:
                line = line[:hash_idx].strip()
                if not line:
                    continue

            if line[0] == "-":
                total_count += 1
                found_xy_for_current = False

            if not found_xy_for_current:
                m = placed_match(line)
                if m is not None:
                    xs_buf.append(float(m.group(1)))
                    ys_buf.append(float(m.group(2)))
                    found_xy_for_current = True

            if ";" in line:
                found_xy_for_current = False

    xs = np.frombuffer(xs_buf, dtype=np.float64)
    ys = np.frombuffer(ys_buf, dtype=np.float64)
    if np.dtype(dtype) != np.float64:
        xs = xs.astype(dtype, copy=False)
        ys = ys.astype(dtype, copy=False)
    else:
        xs = np.ascontiguousarray(xs)
        ys = np.ascontiguousarray(ys)

    return xs, ys, total_count

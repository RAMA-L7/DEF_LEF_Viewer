"""HTTP server and JSON serializer exposing DEF/LEF floorplan rendering & QA to the browser."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import mimetypes
import os
import struct
import tempfile
import threading
import time
import webbrowser
from collections import OrderedDict, deque
from email.parser import BytesParser
from email.policy import default as email_default
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from def_lef_viewer.checks.floorplan import FloorplanReport, analyze_floorplan
from def_lef_viewer.model import (
    DefData,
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
from def_lef_viewer.parsers import parse_def, parse_lef_files
from def_lef_viewer.render.plotter import _compute_unplaced_boxes, metal_color

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_SAMPLE_CACHE: dict[str, dict[str, Any]] = {}

_SCENE_CACHE_MAX = 8
_SCENE_CACHE: OrderedDict[str, bytes] = OrderedDict()
_SCENE_CACHE_LOCK = threading.Lock()

_COMP_STRUCT = struct.Struct("<8f")
_MACRO_STATUS_CODES: dict[str, float] = {
    "PLACED": 0.0,
    "FIXED": 1.0,
    "COVER": 2.0,
    "UNPLACED": 3.0,
}
_STDCELL_STATUS_CODE = 4.0
_MAX_VERBOSE_COMPONENTS = 10_000
_MAX_TRACK_LINES = 2000
_MAX_ROUTED_SHAPES = 5000
_DENSITY_NX = 32
_DENSITY_NY = 32

_ALLOWED_VENDOR_FILES = frozenset({"three.module.js", "three.core.js"})
_PROGRESS_MAX = 64
_PROGRESS: OrderedDict[str, dict[str, Any]] = OrderedDict()
_PROGRESS_LOCK = threading.Lock()

_RATE_LIMIT_WINDOW_SEC = 60.0
_RATE_LIMIT_BUCKETS: dict[str, deque[float]] = {}
_RATE_LIMIT_LOCK = threading.Lock()

_STAGE_PERCENT: dict[str, int] = {
    "uploading": 10,
    "parsing_lef": 30,
    "parsing_def": 55,
    "running_qa": 75,
    "packing_binary": 90,
    "done": 100,
    "error": 100,
}


def _get_max_upload_bytes() -> int:
    raw = os.environ.get("DEF_LEF_MAX_UPLOAD_MB", "250").strip()
    try:
        mb = float(raw) if raw else 250.0
    except ValueError:
        mb = 250.0
    return max(1, int(mb * 1024 * 1024))


def _get_rate_limit() -> int:
    raw = os.environ.get("DEF_LEF_RATE_LIMIT", "30").strip()
    try:
        limit = int(raw) if raw else 30
    except ValueError:
        limit = 30
    return max(1, limit)


def _is_safe_token(value: str) -> bool:
    return bool(value) and ".." not in value and "/" not in value and "\\" not in value


def _set_progress(
    job_id: Optional[str],
    stage: str,
    message: str = "",
    percent: Optional[int] = None,
    error: Optional[str] = None,
) -> None:
    if not job_id or not _is_safe_token(job_id):
        return
    entry: dict[str, Any] = {
        "job_id": job_id,
        "stage": stage,
        "percent": _STAGE_PERCENT.get(stage, 0) if percent is None else percent,
        "message": message,
        "updated_at": time.time(),
    }
    if error is not None:
        entry["error"] = error
    with _PROGRESS_LOCK:
        if job_id in _PROGRESS:
            _PROGRESS.move_to_end(job_id)
        _PROGRESS[job_id] = entry
        while len(_PROGRESS) > _PROGRESS_MAX:
            _PROGRESS.popitem(last=False)


def get_progress(job_id: str) -> Optional[dict[str, Any]]:
    """Return the latest progress snapshot for a given job_id, or None."""
    with _PROGRESS_LOCK:
        entry = _PROGRESS.get(job_id)
        return dict(entry) if entry is not None else None


def _check_rate_limit(client_ip: str) -> bool:
    """Return True if the request is allowed under the sliding-window per-IP limit."""
    limit = _get_rate_limit()
    now = time.monotonic()
    cutoff = now - _RATE_LIMIT_WINDOW_SEC
    with _RATE_LIMIT_LOCK:
        bucket = _RATE_LIMIT_BUCKETS.get(client_ip)
        if bucket is None:
            bucket = deque()
            _RATE_LIMIT_BUCKETS[client_ip] = bucket
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def _store_scene_binary(scene_id: str, data: bytes) -> None:
    with _SCENE_CACHE_LOCK:
        if scene_id in _SCENE_CACHE:
            _SCENE_CACHE.move_to_end(scene_id)
        _SCENE_CACHE[scene_id] = data
        while len(_SCENE_CACHE) > _SCENE_CACHE_MAX:
            _SCENE_CACHE.popitem(last=False)


def get_scene_binary(scene_id: str) -> Optional[bytes]:
    """Retrieve packed float32 component buffer bytes for a cached scene_id."""
    with _SCENE_CACHE_LOCK:
        data = _SCENE_CACHE.get(scene_id)
        if data is not None:
            _SCENE_CACHE.move_to_end(scene_id)
        return data


def _rect_dict(r: Rect) -> dict[str, float]:
    return {"x0": r.x0, "y0": r.y0, "x1": r.x1, "y1": r.y1}


def serialize_floorplan(
    def_data: DefData,
    macros: dict[str, MacroDef],
    report: Optional[FloorplanReport] = None,
) -> dict[str, Any]:
    """Serialize parsed DEF/LEF floorplan geometry, metrics, and QA issues to JSON."""
    if report is None:
        report = analyze_floorplan(def_data, macros)

    units = max(def_data.units, 1)
    die_poly = normalize_die_polygon(def_data.die_polygon)
    die_bbox = polygon_bbox(die_poly) or Rect(0.0, 0.0, 1000.0 * units, 1000.0 * units)
    all_x = [die_bbox.x0, die_bbox.x1]
    all_y = [die_bbox.y0, die_bbox.y1]

    seen_layers: set[str] = set()
    placed_comps = []
    unplaced_comps = []
    for comp in def_data.components:
        if comp.status == "UNPLACED" or comp.x is None or comp.y is None:
            unplaced_comps.append(comp)
        else:
            m = macros.get(comp.cell)
            w_um, h_um = (m.width_um, m.height_um) if m else (10.0, 10.0)
            ew, eh = oriented_size(w_um * units, h_um * units, comp.orient)
            placed_comps.append((comp, Rect(comp.x, comp.y, comp.x + ew, comp.y + eh)))

    unplaced_boxes = _compute_unplaced_boxes(unplaced_comps, macros, units, die_bbox)

    total_components = len(placed_comps) + len(unplaced_boxes)
    include_all_components = total_components <= _MAX_VERBOSE_COMPONENTS

    components_out: list[dict[str, Any]] = []
    halos_out: list[dict[str, float]] = []
    macro_pins_out: list[dict[str, Any]] = []
    macro_obs_out: list[dict[str, Any]] = []
    comp_centers: dict[str, tuple[float, float]] = {}
    comp_bin_buf = bytearray()

    die_w = max(die_bbox.width, 1.0)
    die_h = max(die_bbox.height, 1.0)
    density_counts = [0] * (_DENSITY_NX * _DENSITY_NY)

    def _emit_component(comp, bbox: Rect, is_unplaced: bool) -> None:
        all_x.extend((bbox.x0, bbox.x1))
        all_y.extend((bbox.y0, bbox.y1))
        comp_centers[comp.inst] = bbox.center
        m = macros.get(comp.cell)
        std = is_stdcell(comp, macros)
        w_um, h_um = (m.width_um, m.height_um) if m else (10.0, 10.0)
        w_dbu, h_dbu = w_um * units, h_um * units
        ox_dbu, oy_dbu = (m.origin_um[0] * units, m.origin_um[1] * units) if m else (0.0, 0.0)

        ox, oy = transform_box_point(0.0, 0.0, w_dbu, h_dbu, bbox.x0, bbox.y0, comp.orient, ox_dbu, oy_dbu)
        cx_corner = bbox.x0 if abs(ox - bbox.x0) <= abs(ox - bbox.x1) else bbox.x1
        cy_corner = bbox.y0 if abs(oy - bbox.y0) <= abs(oy - bbox.y1) else bbox.y1

        effective_status = "UNPLACED" if is_unplaced else comp.status
        if effective_status == "UNPLACED":
            status_code = 3.0
        elif std:
            status_code = _STDCELL_STATUS_CODE
        else:
            status_code = _MACRO_STATUS_CODES.get(effective_status.upper(), 0.0)

        comp_bin_buf.extend(
            _COMP_STRUCT.pack(
                float(bbox.x0),
                float(bbox.y0),
                float(bbox.x1),
                float(bbox.y1),
                status_code,
                float(cx_corner),
                float(cy_corner),
                1.0 if std else 0.0,
            )
        )

        if std and not is_unplaced:
            cx, cy = bbox.center
            ix = int((cx - die_bbox.x0) / die_w * _DENSITY_NX)
            iy = int((cy - die_bbox.y0) / die_h * _DENSITY_NY)
            ix = max(0, min(_DENSITY_NX - 1, ix))
            iy = max(0, min(_DENSITY_NY - 1, iy))
            density_counts[iy * _DENSITY_NX + ix] += 1

        if include_all_components or not std:
            components_out.append(
                {
                    "inst": comp.inst,
                    "short_inst": os.path.basename(comp.inst),
                    "cell": comp.cell,
                    "macro_class": m.macro_class if m else "UNKNOWN",
                    "is_stdcell": std,
                    "status": effective_status,
                    "orient": comp.orient,
                    "bbox": _rect_dict(bbox),
                    "pin1_corner": [cx_corner, cy_corner],
                    "halo": list(comp.halo) if comp.halo else None,
                    "details": {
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
                    },
                }
            )

        if comp.halo and not is_unplaced:
            hb = bbox.expanded(*comp.halo)
            halos_out.append(_rect_dict(hb))
            all_x.extend((hb.x0, hb.x1))
            all_y.extend((hb.y0, hb.y1))

        if m is not None and not std:
            for mpin in m.pins.values():
                for lr in mpin.rects:
                    seen_layers.add(lr.layer)
                    scaled = Rect(lr.rect.x0 * units, lr.rect.y0 * units, lr.rect.x1 * units, lr.rect.y1 * units)
                    pr = transform_box_rect(scaled, w_dbu, h_dbu, bbox.x0, bbox.y0, comp.orient, ox_dbu, oy_dbu)
                    macro_pins_out.append({"layer": lr.layer, "rect": _rect_dict(pr)})
                for lp in mpin.polygons:
                    seen_layers.add(lp.layer)
                    spts = tuple((px * units, py * units) for px, py in lp.points)
                    ppts = transform_box_polygon(spts, w_dbu, h_dbu, bbox.x0, bbox.y0, comp.orient, ox_dbu, oy_dbu)
                    macro_pins_out.append({"layer": lp.layer, "polygon": ppts})
            for lr in m.obs:
                seen_layers.add(lr.layer)
                scaled = Rect(lr.rect.x0 * units, lr.rect.y0 * units, lr.rect.x1 * units, lr.rect.y1 * units)
                pr = transform_box_rect(scaled, w_dbu, h_dbu, bbox.x0, bbox.y0, comp.orient, ox_dbu, oy_dbu)
                macro_obs_out.append({"layer": lr.layer, "rect": _rect_dict(pr)})
            for lp in m.obs_polygons:
                seen_layers.add(lp.layer)
                spts = tuple((px * units, py * units) for px, py in lp.points)
                ppts = transform_box_polygon(spts, w_dbu, h_dbu, bbox.x0, bbox.y0, comp.orient, ox_dbu, oy_dbu)
                macro_obs_out.append({"layer": lp.layer, "polygon": ppts})

    for comp, bbox in placed_comps:
        _emit_component(comp, bbox, False)
    for comp, bbox in unplaced_boxes:
        _emit_component(comp, bbox, True)

    comp_bin_bytes = bytes(comp_bin_buf)
    scene_id = hashlib.sha256(comp_bin_bytes).hexdigest()[:16]
    _store_scene_binary(scene_id, comp_bin_bytes)

    pins_out: list[dict[str, Any]] = []
    pin_rects_out: list[dict[str, Any]] = []
    pin_centers: dict[str, tuple[float, float]] = {}

    for pin in def_data.pins:
        if pin.x is None or pin.y is None or pin.status == "UNPLACED":
            continue
        pin_centers[pin.name] = (float(pin.x), float(pin.y))
        direction = (pin.direction or "INOUT").upper()
        if direction not in ("INPUT", "OUTPUT", "INOUT"):
            direction = "INOUT"
        edge, _ = nearest_die_edge((pin.x, pin.y), die_poly)
        layers_str = ", ".join(
            sorted({lr.layer for lr in pin.layer_rects} | {lp.layer for lp in pin.layer_polygons})
        ) or "None"
        pins_out.append(
            {
                "name": pin.name,
                "x": pin.x,
                "y": pin.y,
                "direction": direction,
                "edge": edge,
                "details": {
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
            }
        )
        for lr in pin.layer_rects:
            seen_layers.add(lr.layer)
            pr = transform_local_rect(lr.rect, pin.x, pin.y, pin.orient)
            pin_rects_out.append({"layer": lr.layer, "rect": _rect_dict(pr)})
        for lp in pin.layer_polygons:
            seen_layers.add(lp.layer)
            pts = [transform_local_point(px, py, pin.x, pin.y, pin.orient) for px, py in lp.points]
            pin_rects_out.append({"layer": lp.layer, "polygon": pts})

    rows_out = [
        {
            "x0": r.x,
            "y0": r.y,
            "x1": r.x + max(r.num_x * r.step_x, units),
            "y1": r.y + max(r.num_y * r.step_y, units),
        }
        for r in def_data.rows
    ]
    regions_out = [
        {"name": reg.name, "type": reg.region_type, "rects": [_rect_dict(r) for r in reg.rects]}
        for reg in def_data.regions
    ]
    blockages_out = []
    for blk in def_data.blockages:
        if blk.layer:
            seen_layers.add(blk.layer)
        blockages_out.append(
            {
                "kind": blk.kind,
                "layer": blk.layer,
                "rects": [_rect_dict(r) for r in blk.rects],
                "polygons": [list(p) for p in blk.polygons],
            }
        )

    specialnets_out = []
    for sn in def_data.specialnets:
        for lr in sn.shapes:
            seen_layers.add(lr.layer)
            specialnets_out.append({"layer": lr.layer, "rect": _rect_dict(lr.rect)})

    nets_out = []
    for net in def_data.nets[:1500]:
        pts = []
        endpoints = []
        for conn in net.connections:
            if conn.target == "PIN" and conn.pin in pin_centers:
                pts.append(pin_centers[conn.pin])
                endpoints.append(conn.pin)
            elif conn.target in comp_centers:
                pts.append(comp_centers[conn.target])
                endpoints.append(conn.target)
        if len(pts) >= 2:
            nets_out.append({"name": net.name, "points": pts, "endpoints": endpoints})

    routed_nets_out: list[dict[str, Any]] = []
    for net in def_data.nets:
        if len(routed_nets_out) >= _MAX_ROUTED_SHAPES:
            break
        for lr in net.shapes:
            if len(routed_nets_out) >= _MAX_ROUTED_SHAPES:
                break
            seen_layers.add(lr.layer)
            routed_nets_out.append({"layer": lr.layer, "rect": _rect_dict(lr.rect)})

    raw_track_count = sum(max(t.num_tracks, 0) for t in def_data.tracks)
    track_stride = math.ceil(raw_track_count / _MAX_TRACK_LINES) if raw_track_count > _MAX_TRACK_LINES else 1
    tracks_out: list[dict[str, Any]] = []
    for t in def_data.tracks:
        if len(tracks_out) >= _MAX_TRACK_LINES:
            break
        direction = (t.direction or "").upper()
        layers_list = list(t.layers)
        num = max(t.num_tracks, 0)
        for i in range(0, num, track_stride):
            if len(tracks_out) >= _MAX_TRACK_LINES:
                break
            pos = float(t.start + i * t.step)
            if direction == "X":
                tracks_out.append(
                    {
                        "direction": t.direction,
                        "x0": pos,
                        "y0": float(die_bbox.y0),
                        "x1": pos,
                        "y1": float(die_bbox.y1),
                        "layers": layers_list,
                    }
                )
            elif direction == "Y":
                tracks_out.append(
                    {
                        "direction": t.direction,
                        "x0": float(die_bbox.x0),
                        "y0": pos,
                        "x1": float(die_bbox.x1),
                        "y1": pos,
                        "layers": layers_list,
                    }
                )

    full_bounds = {
        "x0": min(all_x),
        "y0": min(all_y),
        "x1": max(all_x),
        "y1": max(all_y),
    }
    die_bounds = _rect_dict(die_bbox)
    layer_colors = {lay: metal_color(lay) for lay in sorted(seen_layers)}
    density_grid = {
        "nx": _DENSITY_NX,
        "ny": _DENSITY_NY,
        "bounds": die_bounds,
        "counts": density_counts,
        "max_count": max(density_counts) if density_counts else 0,
    }

    return {
        "scene_id": scene_id,
        "binary_url": f"/api/scene/{scene_id}.bin",
        "component_count": total_components,
        "design": def_data.design or "Unnamed",
        "units": units,
        "die_polygon": die_poly,
        "die_bounds": die_bounds,
        "full_bounds": full_bounds,
        "components": components_out,
        "density_grid": density_grid,
        "halos": halos_out,
        "macro_pins": macro_pins_out,
        "macro_obs": macro_obs_out,
        "pins": pins_out,
        "pin_rects": pin_rects_out,
        "rows": rows_out,
        "regions": regions_out,
        "blockages": blockages_out,
        "tracks": tracks_out,
        "specialnets": specialnets_out,
        "routed_nets": routed_nets_out,
        "nets": nets_out,
        "available_layers": sorted(seen_layers),
        "layer_colors": layer_colors,
        "report": report.to_dict(),
    }


def _discover_samples() -> dict[str, dict[str, Any]]:
    samples: dict[str, dict[str, Any]] = {}
    lef_sample = REPO_ROOT / "LEF_2MACRO1 1.txt"
    sq_def = REPO_ROOT / "DEF_MACRO1.txt"
    l_def = REPO_ROOT / "Def_L 1.txt"
    if lef_sample.is_file() and sq_def.is_file():
        samples["square"] = {
            "id": "square",
            "label": "Square Die + Unplaced & Halo (DEF_MACRO1.txt)",
            "def_path": sq_def,
            "lef_paths": [lef_sample],
        }
    if lef_sample.is_file() and l_def.is_file():
        samples["l_shape"] = {
            "id": "l_shape",
            "label": "L-Shape Rectilinear Die (Def_L 1.txt)",
            "def_path": l_def,
            "lef_paths": [lef_sample],
        }
    ispd_candidates: list[Path] = []
    env_ispd = os.environ.get("DEF_LEF_ISPD19_DIR")
    if env_ispd:
        ispd_candidates.append(Path(env_ispd))
    ispd_candidates.append(REPO_ROOT / "benchmarks" / "ispd19_test10")
    ispd_candidates.append(
        Path(
            r"C:\Users\91846\.gemini\antigravity\brain\0ae1bbac-7b21-4eb7-8b13-28c7309c3346\scratch\ispd19_test10\ispd19_test10"
        )
    )
    for ispd_dir in ispd_candidates:
        try:
            ispd_def = ispd_dir / "ispd19_test10.input.def"
            ispd_lef = ispd_dir / "ispd19_test10.input.lef"
            if ispd_def.is_file() and ispd_lef.is_file():
                samples["ispd19_test10"] = {
                    "id": "ispd19_test10",
                    "label": "ISPD19 test10 — 899K Cells, 79 Macros, 9 Metals",
                    "def_path": ispd_def,
                    "lef_paths": [ispd_lef],
                }
                break
        except OSError:
            continue
    return samples


def _parse_multipart_fields(content_type: str, body: bytes) -> dict[str, list[tuple[str, bytes]]]:
    """Parse multipart/form-data into field_name -> list of (filename, data) pairs."""
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = BytesParser(policy=email_default).parsebytes(header_bytes + body)
    if not msg.is_multipart():
        raise ValueError("Expected multipart/form-data payload.")

    fields: dict[str, list[tuple[str, bytes]]] = {}
    for part in msg.iter_parts():
        field_name = part.get_param("name", header="content-disposition")
        if not field_name:
            continue
        filename = part.get_filename() or "upload.txt"
        data = part.get_payload(decode=True) or b""
        if not data:
            continue
        fields.setdefault(field_name, []).append((filename, data))
    return fields


def _parse_multipart(content_type: str, body: bytes) -> tuple[Optional[tuple[str, bytes]], list[tuple[str, bytes]]]:
    """Parse multipart/form-data using stdlib email parser (Python 3.12+ safe)."""
    fields = _parse_multipart_fields(content_type, body)
    def_items = fields.get("def_file") or []
    def_item: Optional[tuple[str, bytes]] = def_items[-1] if def_items else None
    lef_items: list[tuple[str, bytes]] = fields.get("lef_files") or []
    return (def_item, lef_items)


class FloorplanRequestHandler(BaseHTTPRequestHandler):
    """Serves static web assets and DEF/LEF analysis JSON endpoints."""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(
        self,
        path: Path,
        cache_control: str = "no-store",
        content_type_override: Optional[str] = None,
    ) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        if content_type_override is not None:
            content_type = content_type_override
        else:
            ctype, _ = mimetypes.guess_type(str(path))
            ctype = ctype or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
                content_type = f"{ctype}; charset=utf-8"
            else:
                content_type = ctype
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(data)

    def _is_authorized(self) -> bool:
        expected = os.environ.get("DEF_LEF_API_TOKEN", "")
        if not expected:
            return True
        token = self.headers.get("X-API-Token", "")
        if not token:
            auth_header = self.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                token = auth_header[len("Bearer ") :].strip()
        return bool(token) and hmac.compare_digest(token, expected)

    def _check_post_guards(self) -> bool:
        if not self._is_authorized():
            self._send_json({"error": "Unauthorized: invalid or missing API token."}, status=HTTPStatus.UNAUTHORIZED)
            return False
        client_ip = self.client_address[0] if self.client_address else "unknown"
        if not _check_rate_limit(client_ip):
            self._send_json({"error": "Rate limit exceeded. Please try again later."}, status=HTTPStatus.TOO_MANY_REQUESTS)
            return False
        return True

    def _read_bounded_body(self) -> Optional[bytes]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            self._send_json({"error": "Invalid Content-Length header."}, status=HTTPStatus.BAD_REQUEST)
            return None
        if length <= 0:
            self._send_json({"error": "Empty request body."}, status=HTTPStatus.BAD_REQUEST)
            return None
        max_bytes = _get_max_upload_bytes()
        if length > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            self._send_json(
                {"error": f"Upload exceeds maximum allowed size of {max_mb} MB."},
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
            return None
        return self.rfile.read(length)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send_file(STATIC_DIR / "landing.html")
            return
        if parsed.path in ("/features", "/features.html"):
            self._send_file(STATIC_DIR / "features.html")
            return
        if parsed.path in ("/benchmarks", "/benchmarks.html"):
            self._send_file(STATIC_DIR / "benchmarks.html")
            return
        if parsed.path in ("/docs", "/docs.html"):
            self._send_file(STATIC_DIR / "docs.html")
            return
        if parsed.path in ("/app", "/viewer", "/index.html"):
            self._send_file(STATIC_DIR / "index.html")
            return
        if parsed.path in ("/styles.css", "/app.js", "/landing.css", "/site.js"):
            self._send_file(STATIC_DIR / parsed.path.lstrip("/"))
            return
        if parsed.path.startswith("/vendor/"):
            filename = parsed.path[len("/vendor/") :]
            if not _is_safe_token(filename) or filename not in _ALLOWED_VENDOR_FILES:
                self.send_error(HTTPStatus.NOT_FOUND, "Not found")
                return
            self._send_file(
                STATIC_DIR / "vendor" / filename,
                cache_control="public, max-age=3600",
                content_type_override="application/javascript; charset=utf-8",
            )
            return
        if parsed.path.startswith("/img/") and parsed.path.endswith(".png"):
            filename = parsed.path[len("/img/") :]
            if not _is_safe_token(filename):
                self.send_error(HTTPStatus.NOT_FOUND, "Not found")
                return
            self._send_file(STATIC_DIR / "img" / filename, cache_control="public, max-age=3600")
            return
        if parsed.path == "/api/health":
            self._send_json({"status": "ok"})
            return
        if parsed.path.startswith("/api/progress/"):
            job_id = parsed.path[len("/api/progress/") :]
            if not _is_safe_token(job_id):
                self._send_json({"error": "Invalid job_id."}, status=HTTPStatus.NOT_FOUND)
                return
            entry = get_progress(job_id)
            if entry is None:
                self._send_json({"error": "Job not found."}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_json(entry)
            return
        if parsed.path.startswith("/api/scene/") and parsed.path.endswith(".bin"):
            scene_id = parsed.path[len("/api/scene/") : -len(".bin")]
            if not scene_id or "/" in scene_id:
                self._send_json({"error": "Scene not found."}, status=HTTPStatus.NOT_FOUND)
                return
            data = get_scene_binary(scene_id)
            if data is None:
                self._send_json({"error": "Scene not found."}, status=HTTPStatus.NOT_FOUND)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=3600, immutable")
            self.end_headers()
            self.wfile.write(data)
            return
        if parsed.path == "/api/samples":
            samples = _discover_samples()
            self._send_json(
                {
                    "samples": [
                        {"id": s["id"], "label": s["label"]} for s in samples.values()
                    ]
                }
            )
            return
        if parsed.path == "/api/sample":
            qs = parse_qs(parsed.query)
            name = (qs.get("name") or [""])[0]
            samples = _discover_samples()
            if name not in samples:
                self._send_json({"error": f"Unknown sample '{name}'."}, status=HTTPStatus.NOT_FOUND)
                return
            if name in _SAMPLE_CACHE:
                cached = _SAMPLE_CACHE[name]
                if get_scene_binary(cached.get("scene_id", "")) is not None:
                    self._send_json(cached)
                    return
            try:
                info = samples[name]
                cache_json = info["def_path"].parent / f"{name}.cache.json"
                cache_bin = info["def_path"].parent / f"{name}.cache.bin"
                if name == "ispd19_test10" and cache_json.is_file() and cache_bin.is_file():
                    payload = json.loads(cache_json.read_text(encoding="utf-8"))
                    sid = payload.get("scene_id", "")
                    if sid:
                        _store_scene_binary(sid, cache_bin.read_bytes())
                    _SAMPLE_CACHE[name] = payload
                    self._send_json(payload)
                    return
                print(f"[web] Parsing sample '{name}'...", flush=True)
                d = parse_def(info["def_path"])
                m = parse_lef_files(info["lef_paths"])
                rep = analyze_floorplan(d, m)
                payload = serialize_floorplan(d, m, rep)
                if name == "ispd19_test10":
                    _SAMPLE_CACHE[name] = payload
                print(f"[web] Sample '{name}' ready ({payload['component_count']} components).", flush=True)
                self._send_json(payload)
            except Exception as exc:
                print(f"[web] Error loading sample '{name}': {exc}", flush=True)
                self._send_json({"error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/analyze":
            self._handle_analyze(parsed)
            return
        if parsed.path == "/api/diff":
            self._handle_diff()
            return
        if parsed.path == "/api/guide":
            self._handle_guide()
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def _handle_analyze(self, parsed: Any) -> None:
        if not self._check_post_guards():
            return

        qs = parse_qs(parsed.query)
        job_id = (qs.get("job_id") or [""])[0].strip() or None
        if job_id is not None and not _is_safe_token(job_id):
            job_id = None

        try:
            _set_progress(job_id, "uploading", "Receiving uploaded files...")
            body = self._read_bounded_body()
            if body is None:
                _set_progress(job_id, "error", "Upload rejected or empty.", error="Upload rejected or empty.")
                return
            ctype = self.headers.get("Content-Type", "")
            def_item, lef_items = _parse_multipart(ctype, body)
            if def_item is None or not lef_items:
                msg = "Please provide both a DEF file and at least one LEF file."
                _set_progress(job_id, "error", msg, error=msg)
                self._send_json({"error": msg}, status=HTTPStatus.BAD_REQUEST)
                return

            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                def_name, def_bytes = def_item
                def_path = tmp / os.path.basename(def_name)
                def_path.write_bytes(def_bytes)

                lef_paths: list[Path] = []
                for idx, (lname, lbytes) in enumerate(lef_items):
                    lp = tmp / f"{idx}_{os.path.basename(lname)}"
                    lp.write_bytes(lbytes)
                    lef_paths.append(lp)

                _set_progress(job_id, "parsing_lef", f"Parsing {len(lef_paths)} LEF file(s)...")
                m = parse_lef_files(lef_paths)
                _set_progress(job_id, "parsing_def", f"Parsing DEF file '{os.path.basename(def_name)}'...")
                d = parse_def(def_path)
                _set_progress(job_id, "running_qa", "Running floorplan QA checks...")
                rep = analyze_floorplan(d, m)
                _set_progress(job_id, "packing_binary", "Packing binary scene buffer...")
                payload = serialize_floorplan(d, m, rep)
                _set_progress(job_id, "done", "Analysis complete.", percent=100)
                self._send_json(payload)
        except Exception as exc:
            _set_progress(job_id, "error", str(exc), error=str(exc))
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

    def _handle_diff(self) -> None:
        if not self._check_post_guards():
            return

        body = self._read_bounded_body()
        if body is None:
            return

        try:
            ctype = self.headers.get("Content-Type", "")
            fields = _parse_multipart_fields(ctype, body)
            before_items = fields.get("before_def") or []
            after_items = fields.get("after_def") or []
            lef_items = fields.get("lef_files") or []
            if not before_items or not after_items or not lef_items:
                self._send_json(
                    {"error": "Please provide before_def, after_def, and at least one lef_files upload."},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                before_name, before_bytes = before_items[-1]
                before_path = tmp / f"before_{os.path.basename(before_name)}"
                before_path.write_bytes(before_bytes)

                after_name, after_bytes = after_items[-1]
                after_path = tmp / f"after_{os.path.basename(after_name)}"
                after_path.write_bytes(after_bytes)

                lef_paths: list[Path] = []
                for idx, (lname, lbytes) in enumerate(lef_items):
                    lp = tmp / f"{idx}_{os.path.basename(lname)}"
                    lp.write_bytes(lbytes)
                    lef_paths.append(lp)

                macros = parse_lef_files(lef_paths)
                before_def = parse_def(before_path)
                after_def = parse_def(after_path)

                from def_lef_viewer.diff import diff_floorplans

                diff = diff_floorplans(before_def, after_def, macros)
                self._send_json(diff.to_dict())
        except ImportError as exc:
            self._send_json({"error": f"Diff module unavailable: {exc}"}, status=HTTPStatus.NOT_IMPLEMENTED)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

    def _handle_guide(self) -> None:
        if not self._check_post_guards():
            return

        body = self._read_bounded_body()
        if body is None:
            return

        try:
            ctype = self.headers.get("Content-Type", "")
            fields = _parse_multipart_fields(ctype, body)
            guide_items = fields.get("guide_file") or []
            if not guide_items:
                self._send_json(
                    {"error": "Please provide a guide_file upload (.guide or .guide.gz)."},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                guide_name, guide_bytes = guide_items[-1]
                safe_name = os.path.basename(guide_name) or "route.guide"
                guide_path = tmp / safe_name
                guide_path.write_bytes(guide_bytes)

                from def_lef_viewer.parsers.guide_parser import parse_route_guide

                grid = parse_route_guide(guide_path, nx=32, ny=32, max_nets=50000)
                self._send_json(grid)
        except ImportError as exc:
            self._send_json({"error": f"Guide parser unavailable: {exc}"}, status=HTTPStatus.NOT_IMPLEMENTED)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)


class FloorplanWebServer:
    """Managed ThreadingHTTPServer wrapper for programmatic & test control."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.httpd = ThreadingHTTPServer((host, port), FloorplanRequestHandler)
        self.host, self.port = self.httpd.server_address[:2]

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def shutdown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def serve_web(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    """Start the DEF/LEF Viewer web server."""
    srv = FloorplanWebServer(host=host, port=port)
    print(f"DEF/LEF Viewer Web App running at {srv.url}", flush=True)
    if open_browser:
        webbrowser.open(srv.url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()

"""Integration tests for the DEF/LEF Viewer web server and JSON API."""

import http.client
import json
import struct
import threading
import urllib.error
import urllib.request
from pathlib import Path

from def_lef_viewer.model import (
    Component,
    DefData,
    LayerRect,
    MacroDef,
    Net,
    Rect,
    TrackGrid,
)
from def_lef_viewer.web.server import (
    FloorplanWebServer,
    _SCENE_CACHE_MAX,
    get_scene_binary,
    serialize_floorplan,
)

ROOT = Path(__file__).resolve().parent.parent


def _multipart_body(fields: list[tuple[str, str, bytes]]) -> tuple[str, bytes]:
    boundary = "----DefLefTestBoundary12345"
    chunks: list[bytes] = []
    for field_name, filename, content in fields:
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
        )
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return (f"multipart/form-data; boundary={boundary}", b"".join(chunks))


def test_web_server_routes_samples_and_upload() -> None:
    srv = FloorplanWebServer(host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        for page_path in ("/", "/features", "/benchmarks", "/docs", "/app"):
            with urllib.request.urlopen(f"{srv.url}{page_path}") as resp:
                html = resp.read().decode("utf-8")
                assert resp.status == 200
                assert resp.headers.get("Cache-Control") == "no-store"
                assert "DEF/LEF" in html

        for static_path in ("/landing.css", "/site.js", "/styles.css", "/app.js"):
            with urllib.request.urlopen(f"{srv.url}{static_path}") as resp:
                assert resp.status == 200
                assert resp.headers.get("Cache-Control") == "no-store"

        with urllib.request.urlopen(f"{srv.url}/api/health") as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8")) == {"status": "ok"}

        for bad_img_path in ("/img/does_not_exist.png", "/img/../server.py"):
            conn = http.client.HTTPConnection(srv.host, srv.port, timeout=5)
            try:
                conn.request("GET", bad_img_path)
                resp = conn.getresponse()
                resp.read()
                assert resp.status == 404, f"Expected 404 for {bad_img_path}, got {resp.status}"
            finally:
                conn.close()

        with urllib.request.urlopen(f"{srv.url}/api/samples") as resp:
            samples = json.loads(resp.read().decode("utf-8"))["samples"]
            ids = {s["id"] for s in samples}
            assert {"square", "l_shape"} <= ids

        with urllib.request.urlopen(f"{srv.url}/api/sample?name=l_shape") as resp:
            l_payload = json.loads(resp.read().decode("utf-8"))
            assert len(l_payload["die_polygon"]) == 6
            assert l_payload["report"]["summary"]["errors"] == 0
            assert isinstance(l_payload["scene_id"], str)
            assert len(l_payload["scene_id"]) == 16
            assert l_payload["binary_url"] == f"/api/scene/{l_payload['scene_id']}.bin"
            assert l_payload["component_count"] == len(l_payload["components"])
            assert "density_grid" in l_payload
            dg = l_payload["density_grid"]
            assert dg["nx"] == 32 and dg["ny"] == 32
            assert len(dg["counts"]) == 32 * 32
            assert dg["max_count"] == max(dg["counts"])
            assert isinstance(l_payload["tracks"], list)
            assert isinstance(l_payload["routed_nets"], list)

        with urllib.request.urlopen(f"{srv.url}{l_payload['binary_url']}") as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "application/octet-stream"
            raw_bin = resp.read()
            assert int(resp.headers.get("Content-Length", "0")) == len(raw_bin)
            assert len(raw_bin) == l_payload["component_count"] * 32
            for i in range(l_payload["component_count"]):
                x0, y0, x1, y1, status_code, pin1_x, pin1_y, is_std = struct.unpack_from(
                    "<8f", raw_bin, i * 32
                )
                assert x1 >= x0 and y1 >= y0
                assert status_code in (0.0, 1.0, 2.0, 3.0, 4.0)
                assert is_std in (0.0, 1.0)
                assert pin1_x in (x0, x1) or abs(pin1_x - x0) < 1e-2 or abs(pin1_x - x1) < 1e-2
                assert pin1_y in (y0, y1) or abs(pin1_y - y0) < 1e-2 or abs(pin1_y - y1) < 1e-2

        try:
            urllib.request.urlopen(f"{srv.url}/api/scene/0000000000000000.bin")
            assert False, "Expected 404 for unknown scene_id"
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
            err = json.loads(exc.read().decode("utf-8"))
            assert err["error"] == "Scene not found."

        def_bytes = (ROOT / "DEF_MACRO1.txt").read_bytes()
        lef_bytes = (ROOT / "LEF_2MACRO1 1.txt").read_bytes()
        ctype, body = _multipart_body(
            [
                ("def_file", "DEF_MACRO1.txt", def_bytes),
                ("lef_files", "LEF_2MACRO1 1.txt", lef_bytes),
            ]
        )
        req = urllib.request.Request(
            f"{srv.url}/api/analyze",
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            up_payload = json.loads(resp.read().decode("utf-8"))
            assert up_payload["design"] == "rp_top_top"
            assert up_payload["report"]["metrics"]["unplaced_count"] == 1
            assert up_payload["component_count"] == len(up_payload["components"])
            assert up_payload["binary_url"] == f"/api/scene/{up_payload['scene_id']}.bin"

        with urllib.request.urlopen(f"{srv.url}{up_payload['binary_url']}") as resp:
            assert resp.status == 200
            up_bin = resp.read()
            assert len(up_bin) == up_payload["component_count"] * 32
    finally:
        srv.shutdown()


def test_serialize_floorplan_binary_density_tracks_routed_and_lru() -> None:
    macros = {
        "BLK": MacroDef(name="BLK", width_um=10.0, height_um=10.0, macro_class="BLOCK"),
        "INV": MacroDef(name="INV", width_um=1.0, height_um=1.0, macro_class="CORE"),
    }
    def_data = DefData(
        design="synth",
        units=100,
        die_polygon=[(0, 0), (10000, 0), (10000, 10000), (0, 10000)],
        components=[
            Component(inst="m_placed", cell="BLK", status="PLACED", x=0, y=0),
            Component(inst="m_fixed", cell="BLK", status="FIXED", x=2000, y=0),
            Component(inst="m_cover", cell="BLK", status="COVER", x=4000, y=0),
            Component(inst="m_unplaced", cell="BLK", status="UNPLACED"),
            Component(inst="u_std", cell="INV", status="PLACED", x=5000, y=5000),
            Component(inst="u_std_unp", cell="INV", status="UNPLACED"),
        ],
        tracks=[
            TrackGrid(direction="X", start=0, num_tracks=3000, step=10, layers=("M1",)),
            TrackGrid(direction="Y", start=0, num_tracks=3000, step=10, layers=("M2",)),
        ],
        nets=[
            Net(
                name="n1",
                shapes=[
                    LayerRect(layer="M3", rect=Rect(100, 100, 500, 120)),
                ],
            )
        ],
    )

    payload = serialize_floorplan(def_data, macros)
    assert payload["component_count"] == 6
    assert len(payload["tracks"]) <= 2000
    assert len(payload["tracks"]) > 0
    t0 = payload["tracks"][0]
    assert set(t0.keys()) == {"direction", "x0", "y0", "x1", "y1", "layers"}

    assert len(payload["routed_nets"]) == 1
    assert payload["routed_nets"][0]["layer"] == "M3"
    assert "M3" in payload["available_layers"]
    assert "M3" in payload["layer_colors"]

    dg = payload["density_grid"]
    assert dg["nx"] == 32 and dg["ny"] == 32
    assert sum(dg["counts"]) == 1
    assert dg["max_count"] == 1

    raw = get_scene_binary(payload["scene_id"])
    assert raw is not None
    assert len(raw) == 6 * 32
    statuses = [struct.unpack_from("<8f", raw, i * 32)[4] for i in range(6)]
    is_stds = [struct.unpack_from("<8f", raw, i * 32)[7] for i in range(6)]
    assert statuses == [0.0, 1.0, 2.0, 4.0, 3.0, 3.0]
    assert is_stds == [0.0, 0.0, 0.0, 1.0, 0.0, 1.0]

    # Verify LRU eviction keeps at most _SCENE_CACHE_MAX scenes.
    scene_ids = []
    for k in range(_SCENE_CACHE_MAX + 2):
        d_k = DefData(
            design=f"lru_{k}",
            units=100,
            die_polygon=[(0, 0), (10000, 0), (10000, 10000), (0, 10000)],
            components=[Component(inst="m0", cell="BLK", status="PLACED", x=k * 100, y=0)],
        )
        scene_ids.append(serialize_floorplan(d_k, macros)["scene_id"])
    assert get_scene_binary(scene_ids[0]) is None
    assert get_scene_binary(scene_ids[-1]) is not None

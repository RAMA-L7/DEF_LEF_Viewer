"""Integration tests for the DEF/LEF Viewer web server and JSON API."""

import json
import threading
import urllib.request
from pathlib import Path

from def_lef_viewer.web.server import FloorplanWebServer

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
        with urllib.request.urlopen(f"{srv.url}/") as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "DEF/LEF Floorplan Viewer" in html

        with urllib.request.urlopen(f"{srv.url}/api/samples") as resp:
            samples = json.loads(resp.read().decode("utf-8"))["samples"]
            ids = {s["id"] for s in samples}
            assert {"square", "l_shape"} <= ids

        with urllib.request.urlopen(f"{srv.url}/api/sample?name=l_shape") as resp:
            l_payload = json.loads(resp.read().decode("utf-8"))
            assert len(l_payload["die_polygon"]) == 6
            assert l_payload["report"]["summary"]["errors"] == 0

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
    finally:
        srv.shutdown()

"""Hardening, progress polling, diff API, and vendor asset tests for the web server."""

from __future__ import annotations

import http.client
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from def_lef_viewer.web.server import FloorplanWebServer

ROOT = Path(__file__).resolve().parent.parent


def _multipart_body(fields: list[tuple[str, str, bytes]]) -> tuple[str, bytes]:
    boundary = "----DefLefHardeningBoundary67890"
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


def _start_server() -> FloorplanWebServer:
    srv = FloorplanWebServer(host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def test_upload_size_cap_returns_413(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEF_LEF_MAX_UPLOAD_MB", "1")
    srv = _start_server()
    try:
        oversized = b"A" * (1024 * 1024 + 4096)
        ctype, body = _multipart_body(
            [
                ("def_file", "big.def", oversized),
                ("lef_files", "sample.lef", b"MACRO X\nEND X\n"),
            ]
        )
        req = urllib.request.Request(
            f"{srv.url}/api/analyze",
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req)
        assert exc_info.value.code == 413
    finally:
        srv.shutdown()


def test_api_token_auth_401_missing_200_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEF_LEF_API_TOKEN", "secret-test-token")
    srv = _start_server()
    try:
        def_bytes = (ROOT / "DEF_MACRO1.txt").read_bytes()
        lef_bytes = (ROOT / "LEF_2MACRO1 1.txt").read_bytes()
        ctype, body = _multipart_body(
            [
                ("def_file", "DEF_MACRO1.txt", def_bytes),
                ("lef_files", "LEF_2MACRO1 1.txt", lef_bytes),
            ]
        )

        # Missing token -> 401
        req_missing = urllib.request.Request(
            f"{srv.url}/api/analyze",
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_missing)
        assert exc_info.value.code == 401

        # Valid Bearer token -> 200
        req_valid = urllib.request.Request(
            f"{srv.url}/api/analyze",
            data=body,
            headers={
                "Content-Type": ctype,
                "Authorization": "Bearer secret-test-token",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_valid) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload["design"] == "rp_top_top"
    finally:
        srv.shutdown()


def test_progress_endpoint_returns_stage_payload() -> None:
    srv = _start_server()
    try:
        job_id = "testjob123"
        def_bytes = (ROOT / "DEF_MACRO1.txt").read_bytes()
        lef_bytes = (ROOT / "LEF_2MACRO1 1.txt").read_bytes()
        ctype, body = _multipart_body(
            [
                ("def_file", "DEF_MACRO1.txt", def_bytes),
                ("lef_files", "LEF_2MACRO1 1.txt", lef_bytes),
            ]
        )
        req = urllib.request.Request(
            f"{srv.url}/api/analyze?job_id={job_id}",
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200

        with urllib.request.urlopen(f"{srv.url}/api/progress/{job_id}") as resp:
            assert resp.status == 200
            prog = json.loads(resp.read().decode("utf-8"))
            assert isinstance(prog, dict)
            assert any(k in prog for k in ("phase", "stage", "status", "percent", "progress"))
    finally:
        srv.shutdown()


def test_diff_endpoint_reports_moved_macro_counts() -> None:
    srv = _start_server()
    try:
        lef_bytes = (
            b"VERSION 5.8 ;\n"
            b"MACRO M1\n"
            b"  CLASS BLOCK ;\n"
            b"  SIZE 10 BY 10 ;\n"
            b"END M1\n"
            b"END LIBRARY\n"
        )
        before_def = (
            b"VERSION 5.8 ;\n"
            b"DESIGN d_diff ;\n"
            b"UNITS DISTANCE MICRONS 100 ;\n"
            b"DIEAREA ( 0 0 ) ( 10000 10000 ) ;\n"
            b"COMPONENTS 1 ;\n"
            b"- u0 M1 + PLACED ( 1000 1000 ) N ;\n"
            b"END COMPONENTS\n"
            b"END DESIGN\n"
        )
        after_def = (
            b"VERSION 5.8 ;\n"
            b"DESIGN d_diff ;\n"
            b"UNITS DISTANCE MICRONS 100 ;\n"
            b"DIEAREA ( 0 0 ) ( 10000 10000 ) ;\n"
            b"COMPONENTS 1 ;\n"
            b"- u0 M1 + PLACED ( 2500 1000 ) FN ;\n"
            b"END COMPONENTS\n"
            b"END DESIGN\n"
        )
        ctype, body = _multipart_body(
            [
                ("before_def", "before.def", before_def),
                ("after_def", "after.def", after_def),
                ("lef_files", "macros.lef", lef_bytes),
            ]
        )
        req = urllib.request.Request(
            f"{srv.url}/api/diff",
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            diff_data = json.loads(resp.read().decode("utf-8"))
            summary = diff_data.get("summary", diff_data)
            moved_list = diff_data.get("moved_macros", diff_data.get("moved", []))
            moved_count = summary.get(
                "moved_count",
                summary.get("moved_macros_count", len(moved_list)),
            )
            assert moved_count == 1
    finally:
        srv.shutdown()


def test_vendor_three_module_and_traversal_safety() -> None:
    srv = _start_server()
    try:
        with urllib.request.urlopen(f"{srv.url}/vendor/three.module.js") as resp:
            assert resp.status == 200
            js_bytes = resp.read()
            assert len(js_bytes) > 0

        for bad_path in (
            "/vendor/../server.py",
            "/vendor/..%2fserver.py",
            "/img/../server.py",
        ):
            conn = http.client.HTTPConnection(srv.host, srv.port, timeout=5)
            try:
                conn.request("GET", bad_path)
                resp = conn.getresponse()
                resp.read()
                assert resp.status in (400, 403, 404), (
                    f"Expected traversal rejection for {bad_path}, got {resp.status}"
                )
            finally:
                conn.close()
    finally:
        srv.shutdown()

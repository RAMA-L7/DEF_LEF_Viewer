#!/usr/bin/env python3
"""Download ISPD 2019 test10 benchmark and pre-build web viewer cache files."""

from __future__ import annotations

import argparse
import json
import shutil
import ssl
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

BENCHMARK_URL = "https://www.ispd.cc/contests/19/benchmarks/ispd19_test10.tgz"
BENCHMARK_NAME = "ispd19_test10"
TARGET_FILES = (
    "ispd19_test10.input.def",
    "ispd19_test10.input.lef",
)


def download_archive(url: str, dest: Path) -> None:
    """Download archive to dest, falling back to an unverified SSL context only on cert errors."""
    print(f"Downloading {url} ...", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "def-lef-viewer-fetch/1.0"})
    try:
        with urllib.request.urlopen(req) as resp, dest.open("wb") as out:
            shutil.copyfileobj(resp, out)
        return
    except urllib.error.URLError as exc:
        if not isinstance(exc.reason, ssl.SSLError):
            raise
        print(
            f"SSL certificate verification failed ({exc.reason}); retrying without verification...",
            file=sys.stderr,
            flush=True,
        )

    unverified_ctx = ssl._create_unverified_context()
    with urllib.request.urlopen(req, context=unverified_ctx) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)


def extract_benchmark_files(archive_path: Path, out_dir: Path) -> dict[str, Path]:
    """Extract only the target DEF and LEF files into out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target_set = set(TARGET_FILES)
    extracted: dict[str, Path] = {}

    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            name = Path(member.name).name
            if name not in target_set:
                continue
            src = tf.extractfile(member)
            if src is None:
                continue
            dest = out_dir / name
            print(f"Extracting {name} -> {dest}", flush=True)
            with src, dest.open("wb") as out:
                shutil.copyfileobj(src, out)
            extracted[name] = dest

    missing = [name for name in TARGET_FILES if name not in extracted]
    if missing:
        raise RuntimeError(f"Archive did not contain expected file(s): {', '.join(missing)}")
    return extracted


def build_cache(def_path: Path, lef_path: Path, out_dir: Path) -> tuple[Path, Path]:
    """Pre-build JSON and binary scene caches using def_lef_viewer."""
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from def_lef_viewer.checks.floorplan import analyze_floorplan
    from def_lef_viewer.parsers import parse_def, parse_lef_files
    from def_lef_viewer.web.server import get_scene_binary, serialize_floorplan

    print(f"Parsing LEF: {lef_path}", flush=True)
    macros = parse_lef_files([lef_path])

    print(f"Parsing DEF: {def_path}", flush=True)
    def_data = parse_def(def_path)

    print("Running floorplan analysis...", flush=True)
    report = analyze_floorplan(def_data, macros)

    print("Serializing floorplan scene...", flush=True)
    payload = serialize_floorplan(def_data, macros, report)

    scene_id = payload.get("scene_id", "")
    scene_bin = get_scene_binary(scene_id)
    if scene_bin is None:
        raise RuntimeError(f"Failed to retrieve binary scene buffer for scene_id={scene_id!r}.")

    cache_json = out_dir / f"{BENCHMARK_NAME}.cache.json"
    cache_bin = out_dir / f"{BENCHMARK_NAME}.cache.bin"

    cache_json.write_text(json.dumps(payload), encoding="utf-8")
    cache_bin.write_bytes(scene_bin)

    print(
        f"Cache written:\n"
        f"  {cache_json} ({cache_json.stat().st_size:,} bytes)\n"
        f"  {cache_bin} ({cache_bin.stat().st_size:,} bytes)",
        flush=True,
    )
    return cache_json, cache_bin


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download ISPD19 test10 DEF/LEF benchmark and pre-build viewer caches."
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("benchmarks") / BENCHMARK_NAME,
        help="Output directory for extracted files and caches (default: ./benchmarks/ispd19_test10).",
    )
    parser.add_argument(
        "--skip-cache",
        action="store_true",
        help="Download and extract benchmark files without pre-building cache files.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_dir: Path = args.out_dir.resolve()
    def_path = out_dir / TARGET_FILES[0]
    lef_path = out_dir / TARGET_FILES[1]

    if def_path.is_file() and lef_path.is_file():
        print(f"Benchmark files already present in {out_dir}; skipping download.", flush=True)
    else:
        with tempfile.TemporaryDirectory() as tmpdir:
            archive_path = Path(tmpdir) / f"{BENCHMARK_NAME}.tgz"
            download_archive(BENCHMARK_URL, archive_path)
            extract_benchmark_files(archive_path, out_dir)

    if not args.skip_cache:
        build_cache(def_path, lef_path, out_dir)
    else:
        print("Skipping cache generation (--skip-cache).", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

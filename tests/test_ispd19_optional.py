"""Optional slow regression test against the large ISPD19 test10 benchmark."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from def_lef_viewer.checks.floorplan import analyze_floorplan
from def_lef_viewer.parsers import parse_def, parse_lef_files

ROOT = Path(__file__).resolve().parent.parent


def _resolve_ispd19_dir() -> Path:
    env_dir = os.environ.get("DEF_LEF_ISPD19_DIR")
    if env_dir:
        return Path(env_dir)
    return ROOT / "benchmarks" / "ispd19_test10"


@pytest.mark.slow
def test_ispd19_test10_parse_and_analyze() -> None:
    data_dir = _resolve_ispd19_dir()
    def_path = data_dir / "ispd19_test10.input.def"
    if not def_path.is_file():
        pytest.skip(f"ISPD19 test10 DEF not found at {def_path}")

    lef_paths = sorted(data_dir.glob("*.lef"))
    if not lef_paths:
        pytest.skip(f"No ISPD19 test10 LEF files found in {data_dir}")

    def_data = parse_def(def_path)
    macros = parse_lef_files([str(p) for p in lef_paths])
    report = analyze_floorplan(def_data, macros)

    assert report.metrics.total_components == 899404
    assert report.metrics.macro_count == 79
    assert report.metrics.stdcell_count == 899325
    assert report.error_count == 0

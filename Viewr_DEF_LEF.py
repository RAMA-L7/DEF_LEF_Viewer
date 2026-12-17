"""Backward-compatible wrapper for legacy Viewr_DEF_LEF.py invocations."""

from def_lef_viewer.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

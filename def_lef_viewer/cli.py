"""Command-line interface supporting both interactive GUI and headless CI modes."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from def_lef_viewer.checks.floorplan import analyze_floorplan
from def_lef_viewer.parsers import parse_def, parse_lef_files
from def_lef_viewer.render.plotter import LayerVisibility, draw_scene


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="def-lef-viewer",
        description="Visualize VLSI DEF/LEF floorplans and run automated physical design QA checks.",
    )
    parser.add_argument("--def", dest="def_path", help="Path to the input DEF file.")
    parser.add_argument(
        "--lef",
        dest="lef_paths",
        nargs="+",
        action="extend",
        default=[],
        help="Path(s) to one or more LEF files (tech, stdcell, macros).",
    )
    parser.add_argument(
        "--export",
        dest="export_path",
        help="Headless mode: export floorplan image to PNG without opening GUI.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=300,
        help="DPI for --export PNG output (default: 300).",
    )
    parser.add_argument(
        "--summary",
        dest="summary_path",
        help="Headless mode: write JSON floorplan metrics & QA report (use '-' for stdout).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Headless mode: run automated floorplan QA checks and exit non-zero on errors.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="With --check, treat warnings as failures too.",
    )
    parser.add_argument(
        "--show-obs",
        action="store_true",
        help="Render LEF macro OBS geometries in headless export.",
    )
    parser.add_argument(
        "--show-vias",
        action="store_true",
        help="Render via/cut layer geometries in headless export.",
    )
    parser.add_argument(
        "--flightlines",
        action="store_true",
        help="Render signal net flightlines in headless export.",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Launch the interactive browser-based web viewer server.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface for --web server (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for --web server (default: 8765).",
    )
    parser.add_argument(
        "--diff",
        dest="diff_path",
        help="Headless mode: compare --def (before) against this after DEF file and output JSON diff.",
    )
    parser.add_argument(
        "--guide",
        dest="guide_path",
        help="Headless mode: parse a routing .guide file and output congestion summary.",
    )
    parser.add_argument(
        "--no-labels",
        action="store_true",
        help="Hide text labels in headless export.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.web:
        from def_lef_viewer.web.server import serve_web

        serve_web(host=args.host, port=args.port)
        return 0

    headless = bool(
        args.export_path
        or args.summary_path
        or args.check
        or args.diff_path
        or args.guide_path
    )
    if not headless:
        from def_lef_viewer.ui.app import launch_gui

        launch_gui(def_path=args.def_path, lef_paths=args.lef_paths)
        return 0

    if not args.def_path or not args.lef_paths:
        parser.error(
            "Headless options (--export, --summary, --check, --diff, --guide) require --def and --lef."
        )

    def_file = Path(args.def_path)
    if not def_file.is_file():
        print(f"Error: DEF file not found: {def_file}", file=sys.stderr)
        return 2
    missing_lefs = [p for p in args.lef_paths if not Path(p).is_file()]
    if missing_lefs:
        print(f"Error: LEF file(s) not found: {', '.join(missing_lefs)}", file=sys.stderr)
        return 2

    if args.diff_path:
        after_file = Path(args.diff_path)
        if not after_file.is_file():
            print(f"Error: Diff DEF file not found: {after_file}", file=sys.stderr)
            return 2
        from def_lef_viewer.diff import diff_floorplans

        before_def = parse_def(def_file)
        after_def = parse_def(after_file)
        macros = parse_lef_files(args.lef_paths)
        diff_result = diff_floorplans(before_def, after_def, macros)
        diff_obj = diff_result.to_dict() if hasattr(diff_result, "to_dict") else diff_result
        payload = json.dumps(diff_obj, indent=2)
        if args.summary_path and args.summary_path != "-":
            out_json = Path(args.summary_path)
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(payload + "\n", encoding="utf-8")
        else:
            print(payload)
        return 0

    def_data = parse_def(def_file)
    macros = parse_lef_files(args.lef_paths)
    report = analyze_floorplan(def_data, macros)

    if args.guide_path:
        guide_file = Path(args.guide_path)
        if not guide_file.is_file():
            print(f"Error: Route guide file not found: {guide_file}", file=sys.stderr)
            return 2
        from def_lef_viewer.parsers.guide_parser import parse_route_guide

        guide_result = parse_route_guide(guide_file)
        guide_obj = guide_result.to_dict() if hasattr(guide_result, "to_dict") else guide_result
        if isinstance(guide_obj, (dict, list)):
            print(json.dumps(guide_obj, indent=2))
        else:
            print(guide_obj)

    if args.export_path:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(16, 12))
        vis = LayerVisibility(
            macro_obs=args.show_obs,
            vias=args.show_vias,
            flightlines=args.flightlines,
            labels=not args.no_labels,
        )
        draw_scene(ax, def_data, macros, visibility=vis, issues=report.issues)
        out_path = Path(args.export_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_path, dpi=args.dpi, bbox_inches="tight")
        plt.close(fig)

    if args.summary_path:
        payload = json.dumps(report.to_dict(), indent=2)
        if args.summary_path == "-":
            print(payload)
        else:
            out_json = Path(args.summary_path)
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(payload + "\n", encoding="utf-8")

    if args.check:
        m = report.metrics
        print(
            f"Design: {m.design or '-'} | Die: {m.die_area_mm2:.5f} mm^2 | "
            f"Macro Util: {m.macro_utilization_pct:.2f}% | "
            f"Errors: {report.error_count} | Warnings: {report.warning_count}"
        )
        for iss in report.issues:
            print(f"  [{iss.severity}] {iss.code}: {iss.message}")
        if report.error_count > 0 or (args.strict and report.warning_count > 0):
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

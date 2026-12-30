"""Tkinter + Matplotlib interactive GUI for DEF/LEF floorplan visualization and QA."""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.lines import Line2D

from def_lef_viewer.checks.floorplan import FloorplanReport, Issue, analyze_floorplan
from def_lef_viewer.diff import FloorplanDiff, diff_floorplans
from def_lef_viewer.model import DefData, MacroDef
from def_lef_viewer.parsers import parse_def, parse_lef_files
from def_lef_viewer.parsers.guide_parser import parse_route_guide
from def_lef_viewer.render.plotter import (
    LayerVisibility,
    RenderScene,
    apply_visibility,
    draw_scene,
    matches_query,
    update_highlights,
    update_lod,
)


class DefLefViewerApp(tk.Tk):
    """Main interactive desktop application window."""

    def __init__(
        self,
        def_path: Optional[str] = None,
        lef_paths: Optional[list[str]] = None,
    ) -> None:
        super().__init__()
        self.title("DEF/LEF Macro & Floorplan Viewer")
        self.geometry("1460x940")

        self.def_path: str = def_path or ""
        self.lef_paths: list[str] = list(lef_paths or [])
        self.def_data: Optional[DefData] = None
        self.macros: dict[str, MacroDef] = {}
        self.report: Optional[FloorplanReport] = None
        self.scene: Optional[RenderScene] = None
        self.visibility = LayerVisibility()
        self.selected_name: Optional[str] = None
        self._loading = False
        self._load_queue: queue.Queue = queue.Queue()

        # Interaction state
        self._pan_active = False
        self._pan_start_px: tuple[float, float] = (0.0, 0.0)
        self._pan_start_xlim: tuple[float, float] = (0.0, 1.0)
        self._pan_start_ylim: tuple[float, float] = (0.0, 1.0)
        self._ruler_mode = False
        self._ruler_snap = tk.BooleanVar(value=True)
        self._ruler_p1: Optional[tuple[float, float]] = None
        self._ruler_artist: Optional[Line2D] = None
        self._ruler_text = None

        # Route-guide congestion overlay state
        self._guide_data: Optional[dict] = None
        self._guide_artist = None
        self._guide_visible = False

        self._layer_vars: dict[str, tk.BooleanVar] = {}
        self._metal_vars: dict[str, tk.BooleanVar] = {}

        self._build_ui()
        self._bind_canvas_events()

        if self.def_path:
            self.def_entry.insert(0, self.def_path)
        if self.lef_paths:
            self.lef_entry.insert(0, "; ".join(self.lef_paths))
        if self.def_path and self.lef_paths:
            self.load_and_render(blocking=True)
        elif self.def_path or self.lef_paths:
            self.status_var.set("Specify both DEF and LEF files, then click Load.")
        else:
            self.status_var.set("Ready — Browse for a DEF (.def/.def.gz) and LEF file(s) to begin.")

    def _build_ui(self) -> None:
        # Top file & action bar
        ctrl = ttk.Frame(self, padding=(6, 4))
        ctrl.pack(fill=tk.X)

        ttk.Label(ctrl, text="DEF:").pack(side=tk.LEFT, padx=(0, 3))
        self.def_entry = ttk.Entry(ctrl, width=28)
        self.def_entry.pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="Browse...", command=self._browse_def).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Label(ctrl, text="LEF(s):").pack(side=tk.LEFT, padx=(0, 3))
        self.lef_entry = ttk.Entry(ctrl, width=28)
        self.lef_entry.pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="Browse...", command=self._browse_lefs).pack(side=tk.LEFT, padx=(0, 6))

        self.load_btn = ttk.Button(ctrl, text="Load", command=self.load_from_entries)
        self.load_btn.pack(side=tk.LEFT, padx=2)
        self.diff_btn = ttk.Button(ctrl, text="Diff DEFs...", command=self._on_diff_defs)
        self.diff_btn.pack(side=tk.LEFT, padx=2)
        self.guide_btn = ttk.Button(ctrl, text="Load Guide...", command=self._on_load_guide)
        self.guide_btn.pack(side=tk.LEFT, padx=2)
        self.guide_toggle_btn = ttk.Button(
            ctrl, text="Guide: OFF", command=self._toggle_guide, state=tk.DISABLED
        )
        self.guide_toggle_btn.pack(side=tk.LEFT, padx=2)
        self.guide_clear_btn = ttk.Button(
            ctrl, text="Clear Guide", command=self.clear_guide, state=tk.DISABLED
        )
        self.guide_clear_btn.pack(side=tk.LEFT, padx=2)
        self.ruler_btn = ttk.Button(ctrl, text="Ruler: OFF", command=self._toggle_ruler)
        self.ruler_btn.pack(side=tk.LEFT, padx=2)
        ttk.Checkbutton(ctrl, text="Snap", variable=self._ruler_snap).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(ctrl, text="Fit Die", command=self.zoom_to_die).pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="Reset (r)", command=self.reset_view).pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="Save PNG...", command=self.save_png).pack(side=tk.RIGHT, padx=2)

        # Main split pane: Canvas on left, Engineering Sidebar on right
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        canvas_frame = ttk.Frame(paned)
        paned.add(canvas_frame, weight=4)

        self.fig, self.ax = plt.subplots(figsize=(11, 8))
        self.canvas = FigureCanvasTkAgg(self.fig, master=canvas_frame)
        self.toolbar = NavigationToolbar2Tk(self.canvas, canvas_frame)
        self.toolbar.update()
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        sidebar = ttk.Frame(paned, width=370, padding=6)
        paned.add(sidebar, weight=1)

        # Search box (supports * / ? wildcards)
        search_frame = ttk.LabelFrame(sidebar, text="Search (glob * or substring)", padding=4)
        search_frame.pack(fill=tk.X, pady=(0, 6))
        srow = ttk.Frame(search_frame)
        srow.pack(fill=tk.X)
        self.search_var = tk.StringVar()
        search_entry = ttk.Entry(srow, textvariable=self.search_var)
        search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        search_entry.bind("<Return>", lambda _e: self._apply_search())
        ttk.Button(srow, text="Find", width=6, command=self._apply_search).pack(side=tk.LEFT, padx=1)
        ttk.Button(srow, text="Clear", width=6, command=self._clear_search).pack(side=tk.LEFT)

        self.search_list = tk.Listbox(search_frame, height=4)
        self.search_list.pack(fill=tk.X, pady=(4, 0))
        self.search_list.bind("<<ListboxSelect>>", self._on_search_select)

        # Sidebar tabs
        self.tabs = ttk.Notebook(sidebar)
        self.tabs.pack(fill=tk.BOTH, expand=True)

        self._build_layers_tab(self.tabs)
        self._build_inspector_tab(self.tabs)
        self._build_qa_tab(self.tabs)

        # Status bar
        self.status_var = tk.StringVar(value="Ready")
        status_lbl = ttk.Label(self, textvariable=self.status_var, anchor="w", padding=(6, 3))
        status_lbl.pack(fill=tk.X)

    def _build_layers_tab(self, tabs: ttk.Notebook) -> None:
        outer = ttk.Frame(tabs, padding=4)
        tabs.add(outer, text="Layers")

        canvas = tk.Canvas(outer, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        self.layers_inner = ttk.Frame(canvas)
        self.layers_inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=self.layers_inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        layer_specs = [
            ("die", "Die Boundary"),
            ("die_vertices", "Die Vertex Labels"),
            ("placed", "PLACED Macros"),
            ("fixed", "FIXED Macros"),
            ("unplaced", "UNPLACED Macros"),
            ("stdcells", "Standard Cells (CLASS CORE)"),
            ("halos", "Macro Halos"),
            ("macro_pins", "Macro LEF Pins"),
            ("macro_obs", "Macro LEF OBS"),
            ("pins_input", "I/O Pins: INPUT"),
            ("pins_output", "I/O Pins: OUTPUT"),
            ("pins_inout", "I/O Pins: INOUT"),
            ("pin_rects", "I/O Pin LAYER Shapes"),
            ("rows", "Standard Cell Rows"),
            ("regions", "Regions / Voltage Areas"),
            ("blockages", "Placement & Routing Blockages"),
            ("specialnets", "SpecialNets (PDN)"),
            ("tracks", "Routing Tracks"),
            ("routed_nets", "Routed Signal Nets"),
            ("vias", "Vias / Cut Layers"),
            ("density_heatmap", "StdCell Density Heatmap"),
            ("flightlines", "Net Flightlines (Selected / Top)"),
            ("qa_issues", "QA Issue Highlights"),
            ("labels", "LOD Labels"),
        ]
        for attr, label in layer_specs:
            var = tk.BooleanVar(value=getattr(self.visibility, attr))
            self._layer_vars[attr] = var
            ttk.Checkbutton(
                self.layers_inner,
                text=label,
                variable=var,
                command=lambda a=attr, v=var: self._on_toggle_layer(a, v),
            ).pack(anchor="w", pady=1)

        self.metal_frame = ttk.LabelFrame(self.layers_inner, text="Metal / Routing Layers", padding=4)
        self.metal_frame.pack(fill=tk.X, pady=(8, 2))

    def _build_inspector_tab(self, tabs: ttk.Notebook) -> None:
        frame = ttk.Frame(tabs, padding=4)
        self._inspector_tab = frame
        tabs.add(frame, text="Inspector")
        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(btn_row, text="Zoom to Selection", command=self.zoom_to_selection).pack(side=tk.LEFT)
        self.inspector_text = tk.Text(frame, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 9))
        self.inspector_text.pack(fill=tk.BOTH, expand=True)
        self._set_inspector_text(
            "Click any macro or I/O pin on the layout to inspect its properties.\n\n"
            "Enable Ruler mode (with optional Snap) to measure exact distances in um and DBU."
        )

    def _build_qa_tab(self, tabs: ttk.Notebook) -> None:
        frame = ttk.Frame(tabs, padding=4)
        tabs.add(frame, text="QA & Metrics")

        self.metrics_text = tk.Text(frame, height=14, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 9))
        self.metrics_text.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(frame, text="Automated Floorplan Checks (click to zoom):").pack(anchor="w")
        self.issues_list = tk.Listbox(frame, font=("Consolas", 8))
        self.issues_list.pack(fill=tk.BOTH, expand=True)
        self.issues_list.bind("<<ListboxSelect>>", self._on_issue_select)

    def _bind_canvas_events(self) -> None:
        self.canvas.mpl_connect("scroll_event", self._on_scroll)
        self.canvas.mpl_connect("button_press_event", self._on_mouse_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_mouse_move)
        self.canvas.mpl_connect("button_release_event", self._on_mouse_release)
        self.canvas.mpl_connect("key_press_event", self._on_key_press)
        # Global Tkinter key bindings so 'r' / Escape work even if sidebar has focus
        self.bind_all("<KeyPress-r>", self._on_tk_reset_key)
        self.bind_all("<Escape>", self._on_tk_escape_key)

    # ------------------------- File Actions -------------------------

    def _browse_def(self) -> None:
        path = filedialog.askopenfilename(
            title="Select DEF File",
            filetypes=[("DEF files", "*.def *.def.gz *.txt"), ("All files", "*.*")],
        )
        if path:
            self.def_entry.delete(0, tk.END)
            self.def_entry.insert(0, path)

    def _browse_lefs(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select LEF File(s)",
            filetypes=[("LEF files", "*.lef *.lef.gz *.txt"), ("All files", "*.*")],
        )
        if paths:
            self.lef_entry.delete(0, tk.END)
            self.lef_entry.insert(0, "; ".join(paths))

    def load_from_entries(self) -> None:
        self.def_path = self.def_entry.get().strip()
        raw_lef = self.lef_entry.get().strip()
        self.lef_paths = [p.strip() for p in raw_lef.split(";") if p.strip()]
        self.load_and_render(blocking=False)

    def load_and_render(self, blocking: bool = False) -> None:
        if self._loading:
            return
        if not self.def_path or not os.path.isfile(self.def_path):
            messagebox.showwarning("DEF Missing", f"Invalid DEF file path:\n{self.def_path}")
            return
        missing_lefs = [p for p in self.lef_paths if not os.path.isfile(p)]
        if not self.lef_paths or missing_lefs:
            messagebox.showwarning(
                "LEF Missing",
                "Please select at least one valid LEF file.\n" + "\n".join(missing_lefs),
            )
            return

        def _parse_and_analyze() -> tuple[DefData, dict[str, MacroDef], FloorplanReport]:
            d = parse_def(self.def_path)
            m = parse_lef_files(self.lef_paths)
            rep = analyze_floorplan(d, m)
            return (d, m, rep)

        def _finish(result: tuple[DefData, dict[str, MacroDef], FloorplanReport]) -> None:
            self._loading = False
            self.load_btn.config(state=tk.NORMAL)
            self.def_data, self.macros, self.report = result
            self.selected_name = None
            self._full_draw(preserve_view=False)
            self._populate_metal_layer_toggles()
            self._populate_qa_and_metrics()
            self._refresh_search_results()

        if blocking:
            try:
                _finish(_parse_and_analyze())
            except Exception as exc:
                self._loading = False
                self.load_btn.config(state=tk.NORMAL)
                messagebox.showerror("Load Error", str(exc))
            return

        self._loading = True
        self.load_btn.config(state=tk.DISABLED)
        self.status_var.set("Loading and analyzing DEF/LEF...")

        def _worker() -> None:
            try:
                res = _parse_and_analyze()
                self._load_queue.put(("ok", res))
            except Exception as exc:
                self._load_queue.put(("err", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()
        self.after(30, lambda: self._poll_load_queue(_finish))

    def _poll_load_queue(self, on_success) -> None:
        try:
            kind, payload = self._load_queue.get_nowait()
        except queue.Empty:
            if self._loading:
                self.after(30, lambda: self._poll_load_queue(on_success))
            return

        if kind == "ok":
            on_success(payload)
        else:
            self._loading = False
            self.load_btn.config(state=tk.NORMAL)
            self.status_var.set("Load failed.")
            messagebox.showerror("Load Error", payload)

    def save_png(self) -> None:
        base = os.path.splitext(os.path.basename(self.def_path or "floorplan"))[0]
        initial_dir = os.path.dirname(self.def_path) if self.def_path else os.getcwd()
        out = filedialog.asksaveasfilename(
            title="Save Floorplan Export",
            initialdir=initial_dir,
            initialfile=f"{base}_view.png",
            defaultextension=".png",
            filetypes=[("PNG image", "*.png"), ("SVG vector", "*.svg"), ("PDF vector", "*.pdf")],
        )
        if not out:
            return
        try:
            self.fig.savefig(out, dpi=300, bbox_inches="tight")
            self.status_var.set(f"Saved {out}")
        except Exception as exc:
            messagebox.showerror("Save Error", str(exc))

    # ------------------------- Floorplan Diff & Route Guide -------------------------

    def _on_diff_defs(self) -> None:
        init_dir = os.path.dirname(self.def_path) if self.def_path else os.getcwd()
        init_file = os.path.basename(self.def_path) if self.def_path else ""
        before_path = filedialog.askopenfilename(
            title="Select Before DEF File",
            initialdir=init_dir,
            initialfile=init_file,
            filetypes=[("DEF files", "*.def *.def.gz *.txt"), ("All files", "*.*")],
        )
        if not before_path:
            return

        after_path = filedialog.askopenfilename(
            title="Select After DEF File",
            initialdir=os.path.dirname(before_path) or init_dir,
            filetypes=[("DEF files", "*.def *.def.gz *.txt"), ("All files", "*.*")],
        )
        if not after_path:
            return

        lef_dir = os.path.dirname(self.lef_paths[0]) if self.lef_paths else init_dir
        lef_paths = list(
            filedialog.askopenfilenames(
                title="Select LEF File(s)",
                initialdir=lef_dir,
                filetypes=[("LEF files", "*.lef *.lef.gz *.txt"), ("All files", "*.*")],
            )
        )
        if not lef_paths:
            if self.lef_paths:
                lef_paths = list(self.lef_paths)
            else:
                return

        try:
            self.diff_files(before_path, after_path, lef_paths, show_dialog=True)
        except Exception as exc:
            messagebox.showerror("Diff Error", str(exc))

    def diff_files(
        self,
        before_def_path: str,
        after_def_path: str,
        lef_paths: list[str],
        show_dialog: bool = True,
    ) -> FloorplanDiff:
        """Compare two DEF files against the given LEF(s) and show results in Inspector."""
        before_def = parse_def(before_def_path)
        after_def = parse_def(after_def_path)
        if self.macros and list(lef_paths) == list(self.lef_paths):
            macros = self.macros
        else:
            macros = parse_lef_files(lef_paths)

        diff = diff_floorplans(before_def, after_def, macros)
        detail_text, summary_text = self._format_diff_report(diff, before_def_path, after_def_path)
        self._set_inspector_text(detail_text)
        self.tabs.select(self._inspector_tab)

        macro_flips = sum(1 for m in diff.moved_macros if m.orient_changed)
        pin_flips = sum(1 for p in diff.moved_pins if p.orient_changed)
        self.status_var.set(
            f"Diff: {len(diff.moved_macros)} moved macros ({macro_flips} orient flips), "
            f"{len(diff.moved_pins)} moved pins ({pin_flips} flips), "
            f"dMacroUtil={diff.macro_utilization_delta_pct:+.2f}%, "
            f"dStdCellUtil={diff.stdcell_utilization_delta_pct:+.2f}%"
        )
        if show_dialog:
            messagebox.showinfo("Floorplan Diff Summary", summary_text)
        return diff

    @staticmethod
    def _format_diff_report(
        diff: FloorplanDiff,
        before_path: str,
        after_path: str,
    ) -> tuple[str, str]:
        macro_flips = [m for m in diff.moved_macros if m.orient_changed]
        pin_flips = [p for p in diff.moved_pins if p.orient_changed]
        bm = diff.before_metrics
        am = diff.after_metrics

        summary_lines = [
            f"Before: {diff.before_design or os.path.basename(before_path)}",
            f"After:  {diff.after_design or os.path.basename(after_path)}",
            "",
            f"Moved Macros:          {len(diff.moved_macros)} (orientation flips: {len(macro_flips)})",
            f"StdCell Moves:         {diff.stdcell_moved_count}",
            f"Added / Removed Comps: +{len(diff.added_components)} / -{len(diff.removed_components)}",
            f"Moved Pins:            {len(diff.moved_pins)} (orientation flips: {len(pin_flips)})",
            f"Added / Removed Pins:  +{len(diff.added_pins)} / -{len(diff.removed_pins)}",
            f"Macro Util Delta:      {bm.macro_utilization_pct:.2f}% -> {am.macro_utilization_pct:.2f}% ({diff.macro_utilization_delta_pct:+.2f}%)",
            f"StdCell Util Delta:    {bm.stdcell_utilization_pct:.2f}% -> {am.stdcell_utilization_pct:.2f}% ({diff.stdcell_utilization_delta_pct:+.2f}%)",
        ]
        summary_text = "\n".join(summary_lines)

        lines = [
            "=== Floorplan Diff ===",
            f"Before file: {before_path}",
            f"After file:  {after_path}",
            "",
            *summary_lines,
        ]

        if diff.moved_macros:
            lines.append("")
            lines.append(f"--- Moved Macros ({len(diff.moved_macros)}) ---")
            for m in diff.moved_macros[:100]:
                dx = f"{m.dx_um:+.3f}" if m.dx_um is not None else "n/a"
                dy = f"{m.dy_um:+.3f}" if m.dy_um is not None else "n/a"
                dist = f"{m.dist_um:.3f}" if m.dist_um is not None else "n/a"
                orient = (
                    f" orient {m.before_orient}->{m.after_orient} [FLIP]"
                    if m.orient_changed
                    else f" orient {m.after_orient}"
                )
                lines.append(f"  {m.inst} ({m.cell}): dX={dx} um, dY={dy} um, dist={dist} um{orient}")
            if len(diff.moved_macros) > 100:
                lines.append(f"  ... and {len(diff.moved_macros) - 100} more")

        if macro_flips:
            lines.append("")
            lines.append(f"--- Macro Orientation Flips ({len(macro_flips)}) ---")
            for m in macro_flips[:50]:
                lines.append(f"  {m.inst}: {m.before_orient} -> {m.after_orient}")

        if diff.moved_pins or diff.added_pins or diff.removed_pins:
            lines.append("")
            lines.append(
                f"--- Pin Deltas (moved={len(diff.moved_pins)}, "
                f"added={len(diff.added_pins)}, removed={len(diff.removed_pins)}) ---"
            )
            for p in diff.moved_pins[:100]:
                dx = f"{p.dx_um:+.3f}" if p.dx_um is not None else "n/a"
                dy = f"{p.dy_um:+.3f}" if p.dy_um is not None else "n/a"
                dist = f"{p.dist_um:.3f}" if p.dist_um is not None else "n/a"
                orient = (
                    f" orient {p.before_orient}->{p.after_orient} [FLIP]"
                    if p.orient_changed
                    else ""
                )
                lines.append(f"  {p.name}: dX={dx} um, dY={dy} um, dist={dist} um{orient}")
            if len(diff.moved_pins) > 100:
                lines.append(f"  ... and {len(diff.moved_pins) - 100} more")
            if diff.added_pins:
                lines.append(f"  Added pins: {', '.join(diff.added_pins[:50])}")
            if diff.removed_pins:
                lines.append(f"  Removed pins: {', '.join(diff.removed_pins[:50])}")

        if diff.added_components or diff.removed_components:
            lines.append("")
            lines.append("--- Component Additions / Removals ---")
            if diff.added_components:
                lines.append(f"  Added ({len(diff.added_components)}): {', '.join(diff.added_components[:50])}")
            if diff.removed_components:
                lines.append(
                    f"  Removed ({len(diff.removed_components)}): {', '.join(diff.removed_components[:50])}"
                )

        return "\n".join(lines), summary_text

    def _on_load_guide(self) -> None:
        init_dir = os.path.dirname(self.def_path) if self.def_path else os.getcwd()
        path = filedialog.askopenfilename(
            title="Select Route Guide File",
            initialdir=init_dir,
            filetypes=[
                ("Route guide files", "*.guide *.route_guide *.guide.gz *.route_guide.gz *.gz"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            self.load_guide(path)
        except Exception as exc:
            messagebox.showerror("Route Guide Error", str(exc))

    def load_guide(self, path: str, nx: int = 32, ny: int = 32) -> dict:
        """Parse a route-guide file and overlay its 2D congestion grid on the canvas."""
        bounds = None
        if self.def_data is not None and self.def_data.die_polygon:
            pts = self.def_data.die_polygon
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bounds = [min(xs), min(ys), max(xs), max(ys)]

        data = parse_route_guide(path, bounds=bounds, nx=nx, ny=ny)
        self._guide_data = data
        self._guide_visible = True
        self._draw_guide_overlay()
        self.guide_toggle_btn.config(text="Guide: ON", state=tk.NORMAL)
        self.guide_clear_btn.config(state=tk.NORMAL)
        layers_str = ", ".join(data["layers"]) if data["layers"] else "none"
        self.status_var.set(
            f"Guide: {os.path.basename(path)} | nets={data['net_count']} "
            f"rects={data['rect_count']} max={data['max_count']} | layers={layers_str}"
        )
        return data

    def _draw_guide_overlay(self) -> None:
        if self._guide_artist is not None:
            try:
                self._guide_artist.remove()
            except ValueError:
                pass
            self._guide_artist = None

        if self._guide_data is None or not self._guide_visible:
            self.canvas.draw_idle()
            return

        bounds = self._guide_data.get("bounds")
        counts = self._guide_data.get("counts")
        if not bounds or not counts or self._guide_data.get("max_count", 0) <= 0:
            self.canvas.draw_idle()
            return

        extent = [bounds[0], bounds[2], bounds[1], bounds[3]]
        self._guide_artist = self.ax.imshow(
            counts,
            origin="lower",
            extent=extent,
            aspect="auto",
            cmap="inferno",
            alpha=0.45,
            interpolation="nearest",
            zorder=6,
        )
        self.canvas.draw_idle()

    def _toggle_guide(self) -> None:
        if self._guide_data is None:
            return
        self._guide_visible = not self._guide_visible
        if self._guide_artist is not None:
            self._guide_artist.set_visible(self._guide_visible)
            self.canvas.draw_idle()
        elif self._guide_visible:
            self._draw_guide_overlay()
        self.guide_toggle_btn.config(text=f"Guide: {'ON' if self._guide_visible else 'OFF'}")

    def clear_guide(self) -> None:
        if self._guide_artist is not None:
            try:
                self._guide_artist.remove()
            except ValueError:
                pass
            self._guide_artist = None
        self._guide_data = None
        self._guide_visible = False
        self.guide_toggle_btn.config(text="Guide: OFF", state=tk.DISABLED)
        self.guide_clear_btn.config(state=tk.DISABLED)
        self.canvas.draw_idle()
        self.status_var.set("Route guide overlay cleared.")

    # ------------------------- Rendering & Incremental Sync -------------------------

    def _full_draw(self, preserve_view: bool = True) -> None:
        if self.def_data is None:
            return
        prev_xlim = self.ax.get_xlim() if preserve_view and self.scene is not None else None
        prev_ylim = self.ax.get_ylim() if preserve_view and self.scene is not None else None

        issues = self.report.issues if self.report else []
        self.scene = draw_scene(
            self.ax,
            self.def_data,
            self.macros,
            visibility=self.visibility,
            issues=issues,
            search_query=self.search_var.get(),
            selected_name=self.selected_name,
        )
        if prev_xlim is not None and prev_ylim is not None:
            self.ax.set_xlim(*prev_xlim)
            self.ax.set_ylim(*prev_ylim)
            update_lod(self.ax, self.scene, show_labels=self.visibility.labels)

        self._ruler_artist = None
        self._ruler_text = None
        self._guide_artist = None
        if self._guide_data is not None and self._guide_visible:
            self._draw_guide_overlay()
        self.canvas.draw_idle()
        self._update_status_summary()

    def _refresh_incremental(self) -> None:
        """Apply layer visibility, highlights, and LOD in-place without rebuilding patches."""
        if self.scene is None or self.def_data is None:
            return
        apply_visibility(self.scene, self.visibility)
        update_highlights(
            self.ax,
            self.scene,
            self.def_data,
            search_query=self.search_var.get(),
            selected_name=self.selected_name,
            flightlines_enabled=self.visibility.flightlines,
        )
        update_lod(self.ax, self.scene, show_labels=self.visibility.labels)
        self.canvas.draw_idle()

    def _update_status_summary(self) -> None:
        if self.def_data is None or self.report is None:
            return
        m = self.report.metrics
        self.status_var.set(
            f"Design: {m.design or '-'} | 1um={m.units_dbu_per_um} DBU | "
            f"Macros: {m.macro_count} StdCells: {m.stdcell_count} | Pins: {m.total_pins} | "
            f"Errors: {self.report.error_count} Warnings: {self.report.warning_count} | "
            f"Scroll=Zoom, Right/Middle drag=Pan, 'r'=Reset"
        )

    def _populate_metal_layer_toggles(self) -> None:
        for w in self.metal_frame.winfo_children():
            w.destroy()
        self._metal_vars.clear()
        if not self.scene or not self.scene.available_layers:
            ttk.Label(self.metal_frame, text="(No metal layers)").pack(anchor="w")
            return
        for layer in self.scene.available_layers:
            var = tk.BooleanVar(value=layer not in self.visibility.hidden_metal_layers)
            self._metal_vars[layer] = var
            ttk.Checkbutton(
                self.metal_frame,
                text=layer,
                variable=var,
                command=lambda l=layer, v=var: self._on_toggle_metal(l, v),
            ).pack(anchor="w")

    def _populate_qa_and_metrics(self) -> None:
        if self.report is None:
            return
        m = self.report.metrics
        lines = [
            f"Design:           {m.design or '-'}",
            f"Units:            1 um = {m.units_dbu_per_um} DBU",
            f"Die Area:         {m.die_area_um2:,.2f} um^2 ({m.die_area_mm2:.5f} mm^2)",
            f"Macro Area:       {m.macro_area_um2:,.2f} um^2 ({m.macro_utilization_pct:.2f}% util)",
            f"StdCell Area:     {m.stdcell_area_um2:,.2f} um^2 ({m.stdcell_utilization_pct:.2f}% util)",
            f"Components:       {m.total_components} (Macros={m.macro_count}, StdCells={m.stdcell_count})",
            f"Status:           PLACED={m.placed_count}, FIXED={m.fixed_count}, UNPLACED={m.unplaced_count}",
            f"I/O Pins:         {m.total_pins} (Placed={m.placed_pins}, Unplaced={m.unplaced_pins})",
            f"Pin Directions:   {m.pins_by_direction}",
            f"Pin Sides:        {m.pins_by_side}",
            f"Pin Layers:       {m.pins_by_layer}",
            f"Rows/Blk/Regions: {m.row_count} / {m.blockage_count} / {m.region_count}",
        ]
        self.metrics_text.config(state=tk.NORMAL)
        self.metrics_text.delete("1.0", tk.END)
        self.metrics_text.insert("1.0", "\n".join(lines))
        self.metrics_text.config(state=tk.DISABLED)

        self.issues_list.delete(0, tk.END)
        if not self.report.issues:
            self.issues_list.insert(tk.END, "PASS: No floorplan issues detected.")
        else:
            for iss in self.report.issues:
                self.issues_list.insert(tk.END, f"[{iss.severity}] {iss.code}: {iss.message}")

    def _on_toggle_layer(self, attr: str, var: tk.BooleanVar) -> None:
        setattr(self.visibility, attr, var.get())
        self._refresh_incremental()

    def _on_toggle_metal(self, layer: str, var: tk.BooleanVar) -> None:
        if var.get():
            self.visibility.hidden_metal_layers.discard(layer)
        else:
            self.visibility.hidden_metal_layers.add(layer)
        self._refresh_incremental()

    def _set_inspector_text(self, text: str) -> None:
        self.inspector_text.config(state=tk.NORMAL)
        self.inspector_text.delete("1.0", tk.END)
        self.inspector_text.insert("1.0", text)
        self.inspector_text.config(state=tk.DISABLED)

    # ------------------------- Search & Zoom Helpers -------------------------

    def _refresh_search_results(self) -> None:
        q = self.search_var.get().strip()
        self.search_list.delete(0, tk.END)
        if self.scene and q:
            matches = [
                it for it in self.scene.items
                if matches_query(it.name, q) or matches_query(it.details.get("Cell", ""), q)
            ]
            for it in matches[:200]:
                self.search_list.insert(tk.END, f"[{it.kind[:4]}] {it.name}")

    def _apply_search(self) -> None:
        self._refresh_search_results()
        self._refresh_incremental()

    def _clear_search(self) -> None:
        self.search_var.set("")
        self.search_list.delete(0, tk.END)
        self._refresh_incremental()

    def _on_search_select(self, _event) -> None:
        sel = self.search_list.curselection()
        if not sel or not self.scene:
            return
        entry_text = self.search_list.get(sel[0])
        target_name = entry_text.split("] ", 1)[-1]
        for it in self.scene.items:
            if it.name == target_name:
                self.selected_name = it.name
                self._show_item_details(it)
                self._zoom_to_rect(it.bbox.x0, it.bbox.y0, it.bbox.x1, it.bbox.y1, pad_factor=2.5)
                break

    def _on_issue_select(self, _event) -> None:
        sel = self.issues_list.curselection()
        if not sel or not self.report or sel[0] >= len(self.report.issues):
            return
        iss: Issue = self.report.issues[sel[0]]
        if iss.rect is not None:
            self._zoom_to_rect(iss.rect.x0, iss.rect.y0, iss.rect.x1, iss.rect.y1, pad_factor=4.0)

    def _zoom_to_rect(self, x0: float, y0: float, x1: float, y1: float, pad_factor: float = 2.0) -> None:
        if not self.scene:
            return
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        min_span = self.scene.units * 40.0
        half_w = max((x1 - x0) * 0.5 * pad_factor, min_span)
        half_h = max((y1 - y0) * 0.5 * pad_factor, min_span)
        self.ax.set_xlim(cx - half_w, cx + half_w)
        self.ax.set_ylim(cy - half_h, cy + half_h)
        self._refresh_incremental()

    def zoom_to_selection(self) -> None:
        if not self.scene or not self.selected_name:
            return
        for it in self.scene.items:
            if it.name == self.selected_name:
                self._zoom_to_rect(it.bbox.x0, it.bbox.y0, it.bbox.x1, it.bbox.y1, pad_factor=2.5)
                break

    def zoom_to_die(self) -> None:
        if self.scene is None:
            return
        self.ax.set_xlim(*self.scene.die_xlim)
        self.ax.set_ylim(*self.scene.die_ylim)
        update_lod(self.ax, self.scene, show_labels=self.visibility.labels)
        self.canvas.draw_idle()

    def _show_item_details(self, item) -> None:
        lines = [f"{k}: {v}" for k, v in item.details.items()]
        self._set_inspector_text("\n".join(lines))

    # ------------------------- Interactive Zoom / Pan / Ruler / Pick -------------------------

    def reset_view(self) -> None:
        if self.scene is None:
            return
        self.ax.set_xlim(*self.scene.default_xlim)
        self.ax.set_ylim(*self.scene.default_ylim)
        update_lod(self.ax, self.scene, show_labels=self.visibility.labels)
        self.canvas.draw_idle()

    def _toggle_ruler(self) -> None:
        self._ruler_mode = not self._ruler_mode
        self._ruler_p1 = None
        self.ruler_btn.config(text=f"Ruler: {'ON' if self._ruler_mode else 'OFF'}")
        if not self._ruler_mode:
            self._clear_ruler_overlay()

    def _clear_ruler_overlay(self) -> None:
        if self._ruler_artist is not None:
            self._ruler_artist.remove()
            self._ruler_artist = None
        if self._ruler_text is not None:
            self._ruler_text.remove()
            self._ruler_text = None
        self.canvas.draw_idle()

    def _on_scroll(self, event) -> None:
        if event.inaxes != self.ax or event.xdata is None or event.ydata is None:
            return
        scale = 1.0 / 1.2 if event.button == "up" else 1.2
        x0, x1 = self.ax.get_xlim()
        y0, y1 = self.ax.get_ylim()
        self.ax.set_xlim(
            event.xdata - (event.xdata - x0) * scale,
            event.xdata + (x1 - event.xdata) * scale,
        )
        self.ax.set_ylim(
            event.ydata - (event.ydata - y0) * scale,
            event.ydata + (y1 - event.ydata) * scale,
        )
        if self.scene is not None:
            update_lod(self.ax, self.scene, show_labels=self.visibility.labels)
        self.canvas.draw_idle()

    def _on_mouse_press(self, event) -> None:
        if event.inaxes != self.ax:
            return
        if event.button in (2, 3):
            self._pan_active = True
            self._pan_start_px = (event.x, event.y)
            self._pan_start_xlim = self.ax.get_xlim()
            self._pan_start_ylim = self.ax.get_ylim()
            return

        if event.button == 1 and event.xdata is not None and event.ydata is not None:
            if self.toolbar.mode:
                return
            if self._ruler_mode:
                px, py = event.xdata, event.ydata
                if self._ruler_snap.get() and self.scene is not None:
                    tol = abs(self.ax.get_xlim()[1] - self.ax.get_xlim()[0]) * 0.02
                    px, py = self.scene.snap_point(px, py, tol=tol)
                self._handle_ruler_click(px, py)
            elif self.scene is not None:
                tol = abs(self.ax.get_xlim()[1] - self.ax.get_xlim()[0]) * 0.015
                hit = self.scene.hit_test(event.xdata, event.ydata, pin_tol=tol)
                if hit is not None:
                    self.selected_name = hit.name
                    self._show_item_details(hit)
                    self._refresh_incremental()

    def _handle_ruler_click(self, x: float, y: float) -> None:
        if self._ruler_p1 is None:
            self._clear_ruler_overlay()
            self._ruler_p1 = (x, y)
            self.status_var.set(f"Ruler start: ({int(x)}, {int(y)}) DBU — click destination point")
        else:
            self._update_ruler_graphic(self._ruler_p1, (x, y))
            self._report_ruler_distance(self._ruler_p1, (x, y))
            self._ruler_p1 = None

    def _update_ruler_graphic(self, p1: tuple[float, float], p2: tuple[float, float]) -> None:
        units = self.scene.units if self.scene else 1000
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        dist_um = ((dx * dx + dy * dy) ** 0.5) / units
        if self._ruler_artist is None:
            (self._ruler_artist,) = self.ax.plot(
                [p1[0], p2[0]], [p1[1], p2[1]],
                color="#e11d48", linestyle="--", linewidth=1.8, marker="o", markersize=4, zorder=15,
            )
            self._ruler_text = self.ax.text(
                (p1[0] + p2[0]) * 0.5,
                (p1[1] + p2[1]) * 0.5,
                f"{dist_um:.3f} um",
                fontsize=8,
                color="#881337",
                bbox=dict(boxstyle="round,pad=0.2", fc="#ffe4e6", ec="#e11d48", alpha=0.9),
                zorder=16,
            )
        else:
            self._ruler_artist.set_data([p1[0], p2[0]], [p1[1], p2[1]])
            self._ruler_text.set_position(((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5))
            self._ruler_text.set_text(f"{dist_um:.3f} um")
        self.canvas.draw_idle()

    def _report_ruler_distance(self, p1: tuple[float, float], p2: tuple[float, float]) -> None:
        units = self.scene.units if self.scene else 1000
        dx = abs(p2[0] - p1[0])
        dy = abs(p2[1] - p1[1])
        dist = (dx * dx + dy * dy) ** 0.5
        msg = (
            f"Ruler Measurement:\n"
            f"  P1: ({p1[0]:.0f}, {p1[1]:.0f}) DBU  ({p1[0]/units:.3f}, {p1[1]/units:.3f}) um\n"
            f"  P2: ({p2[0]:.0f}, {p2[1]:.0f}) DBU  ({p2[0]/units:.3f}, {p2[1]/units:.3f}) um\n"
            f"  dX: {dx/units:.3f} um ({dx:.0f} DBU)\n"
            f"  dY: {dy/units:.3f} um ({dy:.0f} DBU)\n"
            f"  Distance: {dist/units:.3f} um ({dist:.0f} DBU)"
        )
        self._set_inspector_text(msg)
        self.status_var.set(f"Ruler: {dist/units:.3f} um (dX={dx/units:.3f}, dY={dy/units:.3f} um)")

    def _on_mouse_move(self, event) -> None:
        if event.inaxes != self.ax:
            return
        if self._pan_active:
            bbox = self.ax.get_window_extent()
            if bbox.width <= 0 or bbox.height <= 0:
                return
            dx_px = event.x - self._pan_start_px[0]
            dy_px = event.y - self._pan_start_px[1]
            dx_data = dx_px * (self._pan_start_xlim[1] - self._pan_start_xlim[0]) / bbox.width
            dy_data = dy_px * (self._pan_start_ylim[1] - self._pan_start_ylim[0]) / bbox.height
            self.ax.set_xlim(self._pan_start_xlim[0] - dx_data, self._pan_start_xlim[1] - dx_data)
            self.ax.set_ylim(self._pan_start_ylim[0] - dy_data, self._pan_start_ylim[1] - dy_data)
            if self.scene is not None:
                update_lod(self.ax, self.scene, show_labels=self.visibility.labels)
            self.canvas.draw_idle()
            return

        if event.xdata is not None and event.ydata is not None:
            if self._ruler_mode and self._ruler_p1 is not None:
                px, py = event.xdata, event.ydata
                if self._ruler_snap.get() and self.scene is not None:
                    tol = abs(self.ax.get_xlim()[1] - self.ax.get_xlim()[0]) * 0.02
                    px, py = self.scene.snap_point(px, py, tol=tol)
                self._update_ruler_graphic(self._ruler_p1, (px, py))
                return
            if self.scene is not None:
                u = self.scene.units
                tol = abs(self.ax.get_xlim()[1] - self.ax.get_xlim()[0]) * 0.01
                hit = self.scene.hit_test(event.xdata, event.ydata, pin_tol=tol)
                hover_str = f" | {hit.kind}: {hit.name}" if hit else ""
                self.status_var.set(
                    f"Cursor: ({event.xdata:.0f}, {event.ydata:.0f}) DBU | "
                    f"({event.xdata/u:.3f}, {event.ydata/u:.3f}) um{hover_str}"
                )

    def _on_mouse_release(self, event) -> None:
        if event.button in (2, 3):
            self._pan_active = False

    def _on_key_press(self, event) -> None:
        if event.key == "r":
            self.reset_view()
        elif event.key == "escape":
            self._ruler_p1 = None
            self._clear_ruler_overlay()

    def _on_tk_reset_key(self, event) -> None:
        if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
            return
        self.reset_view()

    def _on_tk_escape_key(self, _event) -> None:
        self._ruler_p1 = None
        self._clear_ruler_overlay()


def launch_gui(def_path: Optional[str] = None, lef_paths: Optional[list[str]] = None) -> None:
    """Start the Tkinter DEF/LEF Viewer GUI."""
    app = DefLefViewerApp(def_path=def_path, lef_paths=lef_paths)
    app.mainloop()

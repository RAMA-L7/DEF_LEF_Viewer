(() => {
  const canvas = document.getElementById("floorplanCanvas");
  const ctx = canvas.getContext("2d");

  const uploadForm = document.getElementById("uploadForm");
  const defInput = document.getElementById("defInput");
  const lefInput = document.getElementById("lefInput");
  const sampleSelect = document.getElementById("sampleSelect");
  const loadSampleBtn = document.getElementById("loadSampleBtn");
  const rulerBtn = document.getElementById("rulerBtn");
  const snapCheck = document.getElementById("snapCheck");
  const fitDieBtn = document.getElementById("fitDieBtn");
  const resetBtn = document.getElementById("resetBtn");
  const exportPngBtn = document.getElementById("exportPngBtn");

  const searchInput = document.getElementById("searchInput");
  const searchBtn = document.getElementById("searchBtn");
  const clearSearchBtn = document.getElementById("clearSearchBtn");
  const searchResults = document.getElementById("searchResults");

  const metricsGrid = document.getElementById("metricsGrid");
  const issuesList = document.getElementById("issuesList");
  const semanticLayersEl = document.getElementById("semanticLayers");
  const metalLayersEl = document.getElementById("metalLayers");
  const inspectorPre = document.getElementById("inspectorPre");
  const zoomSelBtn = document.getElementById("zoomSelBtn");
  const statusBar = document.getElementById("statusBar");
  const errorBanner = document.getElementById("errorBanner");

  let data = null;
  let view = { x0: 0, y0: 0, x1: 1000, y1: 1000 };
  let selectedName = null;
  let searchQuery = "";
  let rulerMode = false;
  let rulerP1 = null;
  let rulerP2 = null;
  let panState = { active: false, moved: false, startX: 0, startY: 0, startView: null };

  const visibility = {
    die: true,
    die_vertices: true,
    placed: true,
    fixed: true,
    unplaced: true,
    stdcells: true,
    halos: true,
    macro_pins: true,
    macro_obs: false,
    pins_input: true,
    pins_output: true,
    pins_inout: true,
    pin_rects: true,
    rows: true,
    regions: true,
    blockages: true,
    specialnets: true,
    flightlines: false,
    qa_issues: true,
    labels: true,
    hidden_metals: new Set(),
  };

  const LAYER_LABELS = [
    ["die", "Die Boundary"],
    ["die_vertices", "Die Vertex Labels"],
    ["placed", "PLACED Macros"],
    ["fixed", "FIXED Macros"],
    ["unplaced", "UNPLACED Macros"],
    ["stdcells", "Standard Cells (CORE)"],
    ["halos", "Macro Halos"],
    ["macro_pins", "Macro LEF Pins"],
    ["macro_obs", "Macro LEF OBS"],
    ["pins_input", "I/O Pins: INPUT"],
    ["pins_output", "I/O Pins: OUTPUT"],
    ["pins_inout", "I/O Pins: INOUT"],
    ["pin_rects", "I/O Pin LAYER Shapes"],
    ["rows", "Standard Cell Rows"],
    ["regions", "Regions / Voltage Areas"],
    ["blockages", "Blockages"],
    ["specialnets", "SpecialNets (PDN)"],
    ["flightlines", "Net Flightlines"],
    ["qa_issues", "QA Issue Highlights"],
    ["labels", "LOD Labels"],
  ];

  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.tab).classList.add("active");
    });
  });

  function showError(msg) {
    if (!msg) {
      errorBanner.classList.add("hidden");
      errorBanner.textContent = "";
    } else {
      errorBanner.textContent = msg;
      errorBanner.classList.remove("hidden");
    }
  }

  function resizeCanvas() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    render();
  }

  window.addEventListener("resize", resizeCanvas);

  function getScale() {
    const w = canvas.width;
    const h = canvas.height;
    const vw = Math.max(view.x1 - view.x0, 1);
    const vh = Math.max(view.y1 - view.y0, 1);
    return Math.min(w / vw, h / vh);
  }

  function worldToScreen(wx, wy) {
    const scale = getScale();
    const cx = (view.x0 + view.x1) * 0.5;
    const cy = (view.y0 + view.y1) * 0.5;
    return {
      x: canvas.width * 0.5 + (wx - cx) * scale,
      y: canvas.height * 0.5 - (wy - cy) * scale,
    };
  }

  function screenToWorld(sx, sy) {
    const dpr = window.devicePixelRatio || 1;
    const px = sx * dpr;
    const py = sy * dpr;
    const scale = getScale();
    const cx = (view.x0 + view.x1) * 0.5;
    const cy = (view.y0 + view.y1) * 0.5;
    return {
      x: cx + (px - canvas.width * 0.5) / scale,
      y: cy - (py - canvas.height * 0.5) / scale,
    };
  }

  function setBounds(b, padXFrac = 0.08, padYFrac = 0.1) {
    const sw = Math.max(b.x1 - b.x0, 100);
    const sh = Math.max(b.y1 - b.y0, 100);
    view = {
      x0: b.x0 - sw * padXFrac,
      x1: b.x1 + sw * padXFrac,
      y0: b.y0 - sh * padYFrac,
      y1: b.y1 + sh * padYFrac,
    };
    render();
  }

  function matchesQuery(text, query) {
    const q = query.trim().toLowerCase();
    if (!q) return false;
    const t = String(text || "").toLowerCase();
    if (q.includes("*") || q.includes("?")) {
      const escaped = q
        .replace(/[.+^${}()|[\]\\]/g, "\\$&")
        .replace(/\*/g, ".*")
        .replace(/\?/g, ".");
      return new RegExp(`^${escaped}$`).test(t);
    }
    return t.includes(q);
  }

  function drawRect(r, fill, stroke, lineWidth = 1.2, dash = []) {
    const p0 = worldToScreen(r.x0, r.y1);
    const p1 = worldToScreen(r.x1, r.y0);
    const w = Math.max(1, p1.x - p0.x);
    const h = Math.max(1, p1.y - p0.y);
    ctx.save();
    if (dash.length) ctx.setLineDash(dash);
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fillRect(p0.x, p0.y, w, h);
    }
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = lineWidth;
      ctx.strokeRect(p0.x, p0.y, w, h);
    }
    ctx.restore();
  }

  function drawPolygon(pts, fill, stroke, lineWidth = 1.2, dash = []) {
    if (!pts || pts.length < 3) return;
    ctx.save();
    if (dash.length) ctx.setLineDash(dash);
    ctx.beginPath();
    pts.forEach((pt, idx) => {
      const sp = worldToScreen(pt[0], pt[1]);
      if (idx === 0) ctx.moveTo(sp.x, sp.y);
      else ctx.lineTo(sp.x, sp.y);
    });
    ctx.closePath();
    if (fill) {
      ctx.fillStyle = fill;
      ctx.fill();
    }
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
    }
    ctx.restore();
  }

  function render() {
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    if (!data) return;

    const scale = getScale();
    const viewW = canvas.width / scale;
    const viewH = canvas.height / scale;

    // 1. Rows
    if (visibility.rows) {
      data.rows.forEach((r) => drawRect(r, null, "rgba(148,163,184,0.45)", 0.8 * dpr));
    }

    // 2. Regions
    if (visibility.regions) {
      data.regions.forEach((reg) => {
        reg.rects.forEach((r) => drawRect(r, "rgba(6,182,212,0.10)", "#06b6d4", 1.2 * dpr, [6 * dpr, 4 * dpr]));
      });
    }

    // 3. Blockages
    if (visibility.blockages) {
      data.blockages.forEach((blk) => {
        if (blk.layer && visibility.hidden_metals.has(blk.layer)) return;
        const fill = blk.kind === "PLACEMENT" ? "rgba(100,116,139,0.25)" : "rgba(251,113,133,0.22)";
        const stroke = blk.kind === "PLACEMENT" ? "#64748b" : "#fb7185";
        blk.rects.forEach((r) => drawRect(r, fill, stroke, 1 * dpr, [4 * dpr, 3 * dpr]));
        blk.polygons.forEach((p) => drawPolygon(p, fill, stroke, 1 * dpr, [4 * dpr, 3 * dpr]));
      });
    }

    // 4. SpecialNets
    if (visibility.specialnets) {
      data.specialnets.forEach((sn) => {
        if (visibility.hidden_metals.has(sn.layer)) return;
        const col = data.layer_colors[sn.layer] || "#2563eb";
        drawRect(sn.rect, col + "66", col, 0.5 * dpr);
      });
    }

    // 5. Halos
    if (visibility.halos) {
      data.halos.forEach((h) => drawRect(h, null, "#f59e0b", 1.4 * dpr, [3 * dpr, 3 * dpr]));
    }

    // 6. Components
    const statusStyles = {
      PLACED: ["rgba(44,160,44,0.55)", "#2ca02c", []],
      FIXED: ["rgba(31,119,180,0.55)", "#1f77b4", []],
      COVER: ["rgba(23,190,207,0.55)", "#17becf", []],
      UNPLACED: ["rgba(214,39,40,0.35)", "#d62728", [6 * dpr, 4 * dpr]],
      STDCELL: ["rgba(134,239,172,0.45)", "#22c55e", []],
    };

    data.components.forEach((c) => {
      const show =
        (c.status === "UNPLACED" && visibility.unplaced) ||
        (c.status !== "UNPLACED" && c.is_stdcell && visibility.stdcells) ||
        (!c.is_stdcell && c.status === "FIXED" && visibility.fixed) ||
        (!c.is_stdcell && (c.status === "PLACED" || c.status === "COVER") && visibility.placed);
      if (!show) return;

      const [fill, stroke, dash] = c.is_stdcell && c.status !== "UNPLACED" ? statusStyles.STDCELL : (statusStyles[c.status] || statusStyles.PLACED);
      drawRect(c.bbox, fill, stroke, 1.2 * dpr, dash);

      if (!c.is_stdcell) {
        const b = c.bbox;
        const [ox, oy] = c.pin1_corner;
        const tick = Math.min(b.x1 - b.x0, b.y1 - b.y0) * 0.14;
        const dx = Math.abs(ox - b.x0) < 1e-3 ? tick : -tick;
        const dy = Math.abs(oy - b.y0) < 1e-3 ? tick : -tick;
        const pA = worldToScreen(ox + dx, oy);
        const pB = worldToScreen(ox, oy + dy);
        ctx.save();
        ctx.strokeStyle = "#0f172a";
        ctx.lineWidth = 1.5 * dpr;
        ctx.beginPath();
        ctx.moveTo(pA.x, pA.y);
        ctx.lineTo(pB.x, pB.y);
        ctx.stroke();
        ctx.restore();
      }
    });

    // 7. Macro LEF OBS & Pins
    if (visibility.macro_obs) {
      data.macro_obs.forEach((item) => {
        if (visibility.hidden_metals.has(item.layer)) return;
        const col = data.layer_colors[item.layer] || "#64748b";
        if (item.rect) drawRect(item.rect, col + "40", col, 0.5 * dpr);
        if (item.polygon) drawPolygon(item.polygon, col + "40", col, 0.5 * dpr);
      });
    }
    if (visibility.macro_pins) {
      data.macro_pins.forEach((item) => {
        if (visibility.hidden_metals.has(item.layer)) return;
        const col = data.layer_colors[item.layer] || "#2563eb";
        if (item.rect) drawRect(item.rect, col + "cc", "#0f172a", 0.5 * dpr);
        if (item.polygon) drawPolygon(item.polygon, col + "cc", "#0f172a", 0.5 * dpr);
      });
    }

    // 8. Die polygon & vertices
    if (visibility.die && data.die_polygon.length >= 3) {
      drawPolygon(data.die_polygon, null, "#1f2937", 2.2 * dpr);
      if (visibility.die_vertices) {
        ctx.save();
        ctx.font = `${11 * dpr}px ui-monospace, Consolas, monospace`;
        data.die_polygon.forEach(([vx, vy]) => {
          const sp = worldToScreen(vx, vy);
          ctx.fillStyle = "#1f2937";
          ctx.beginPath();
          ctx.arc(sp.x, sp.y, 4 * dpr, 0, Math.PI * 2);
          ctx.fill();
          const lbl = `(${vx},${vy})`;
          const tw = ctx.measureText(lbl).width;
          ctx.fillStyle = "rgba(255,255,255,0.78)";
          ctx.fillRect(sp.x + 4 * dpr, sp.y - 14 * dpr, tw + 4 * dpr, 13 * dpr);
          ctx.fillStyle = "#1f2937";
          ctx.fillText(lbl, sp.x + 6 * dpr, sp.y - 4 * dpr);
        });
        ctx.restore();
      }
    }

    // 9. Pin LAYER shapes & Pin triangles
    if (visibility.pin_rects) {
      data.pin_rects.forEach((item) => {
        if (visibility.hidden_metals.has(item.layer)) return;
        const col = data.layer_colors[item.layer] || "#0891b2";
        if (item.rect) drawRect(item.rect, col + "d9", "#0f172a", 0.5 * dpr);
        if (item.polygon) drawPolygon(item.polygon, col + "d9", "#0f172a", 0.5 * dpr);
      });
    }

    const pinColors = { INPUT: "#ff7f0e", OUTPUT: "#9467bd", INOUT: "#121210" };
    const triSize = 6 * dpr;
    data.pins.forEach((p) => {
      const show =
        (p.direction === "INPUT" && visibility.pins_input) ||
        (p.direction === "OUTPUT" && visibility.pins_output) ||
        (p.direction === "INOUT" && visibility.pins_inout);
      if (!show) return;
      const sp = worldToScreen(p.x, p.y);
      const angle = { top: -Math.PI / 2, right: 0, bottom: Math.PI / 2, left: Math.PI }[p.edge] || 0;
      ctx.save();
      ctx.translate(sp.x, sp.y);
      ctx.rotate(angle);
      ctx.beginPath();
      ctx.moveTo(triSize, 0);
      ctx.lineTo(-triSize * 0.7, -triSize * 0.7);
      ctx.lineTo(-triSize * 0.7, triSize * 0.7);
      ctx.closePath();
      ctx.fillStyle = pinColors[p.direction] || "#121210";
      ctx.fill();
      ctx.strokeStyle = "#000000";
      ctx.lineWidth = 0.8 * dpr;
      ctx.stroke();
      ctx.restore();
    });

    // 10. Flightlines
    if (visibility.flightlines && data.nets.length) {
      const netsToDraw = selectedName
        ? data.nets.filter((n) => n.endpoints.includes(selectedName))
        : data.nets.slice(0, 500);
      ctx.save();
      ctx.strokeStyle = "rgba(14, 165, 233, 0.55)";
      ctx.lineWidth = 1.2 * dpr;
      netsToDraw.forEach((n) => {
        const p0 = worldToScreen(n.points[0][0], n.points[0][1]);
        for (let i = 1; i < n.points.length; i++) {
          const pi = worldToScreen(n.points[i][0], n.points[i][1]);
          ctx.beginPath();
          ctx.moveTo(p0.x, p0.y);
          ctx.lineTo(pi.x, pi.y);
          ctx.stroke();
        }
      });
      ctx.restore();
    }

    // 11. QA issue overlays
    if (visibility.qa_issues) {
      data.report.issues.forEach((iss) => {
        if (!iss.rect_dbu) return;
        const [x0, y0, x1, y1] = iss.rect_dbu;
        const pad = Math.max(data.units * 2, 1);
        drawRect(
          { x0: x0 - pad, y0: y0 - pad, x1: x1 + pad, y1: y1 + pad },
          null,
          "#ef4444",
          2.2 * dpr
        );
      });
    }

    // 12. Search / Selection Highlights
    data.components.forEach((c) => {
      const match = searchQuery && (matchesQuery(c.inst, searchQuery) || matchesQuery(c.cell, searchQuery));
      if (match || c.inst === selectedName) {
        drawRect(c.bbox, "rgba(253,224,71,0.45)", "#ca8a04", 2.5 * dpr);
      }
    });
    const pinPad = Math.max(viewW * 0.008, data.units);
    data.pins.forEach((p) => {
      const match = searchQuery && matchesQuery(p.name, searchQuery);
      if (match || p.name === selectedName) {
        drawRect(
          { x0: p.x - pinPad, y0: p.y - pinPad, x1: p.x + pinPad, y1: p.y + pinPad },
          "rgba(253,224,71,0.5)",
          "#ca8a04",
          2 * dpr
        );
      }
    });

    // 13. LOD Labels
    if (visibility.labels) {
      ctx.save();
      ctx.font = `${11 * dpr}px ui-monospace, Consolas, monospace`;
      data.components.forEach((c) => {
        if (c.is_stdcell) return;
        const bw = c.bbox.x1 - c.bbox.x0;
        const bh = c.bbox.y1 - c.bbox.y0;
        if (bw / viewW < 0.04 || bh / viewH < 0.025) return;
        const sp = worldToScreen(c.bbox.x0 + bw * 0.04, (c.bbox.y0 + c.bbox.y1) * 0.5);
        const boxPxW = bw * scale * 0.92;
        const tag = c.status === "UNPLACED" ? `${c.short_inst} (UNPLACED)` : `${c.short_inst} [${c.orient}]`;
        let line1 = tag;
        let line2 = c.cell;
        if (ctx.measureText(line1).width > boxPxW) line1 = line1.slice(0, 18) + "...";
        if (ctx.measureText(line2).width > boxPxW) line2 = line2.slice(0, 18) + "...";
        ctx.fillStyle = "#0f172a";
        ctx.fillText(line1, sp.x, sp.y - 6 * dpr);
        ctx.fillText(line2, sp.x, sp.y + 8 * dpr);
      });

      ctx.font = `${10 * dpr}px ui-monospace, Consolas, monospace`;
      const placedPinLbls = [];
      const minDxPx = 68 * dpr;
      const minDyPx = 18 * dpr;
      data.pins.forEach((p) => {
        const sp = worldToScreen(p.x, p.y);
        if (sp.x < 0 || sp.x > canvas.width || sp.y < 0 || sp.y > canvas.height) return;
        const clash = placedPinLbls.some(([lx, ly]) => Math.abs(sp.x - lx) < minDxPx && Math.abs(sp.y - ly) < minDyPx);
        if (clash) return;
        placedPinLbls.push([sp.x, sp.y]);
        const tw = ctx.measureText(p.name).width;
        ctx.fillStyle = "rgba(255,255,255,0.75)";
        ctx.fillRect(sp.x - tw * 0.5 - 2 * dpr, sp.y - 16 * dpr, tw + 4 * dpr, 12 * dpr);
        ctx.fillStyle = "#0f172a";
        ctx.fillText(p.name, sp.x - tw * 0.5, sp.y - 6 * dpr);
      });
      ctx.restore();
    }

    // 14. Ruler overlay
    if (rulerP1 && rulerP2) {
      const a = worldToScreen(rulerP1[0], rulerP1[1]);
      const b = worldToScreen(rulerP2[0], rulerP2[1]);
      const dx = rulerP2[0] - rulerP1[0];
      const dy = rulerP2[1] - rulerP1[1];
      const distUm = Math.hypot(dx, dy) / data.units;
      ctx.save();
      ctx.strokeStyle = "#e11d48";
      ctx.lineWidth = 2 * dpr;
      ctx.setLineDash([6 * dpr, 4 * dpr]);
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
      ctx.setLineDash([]);
      [a, b].forEach((pt) => {
        ctx.fillStyle = "#e11d48";
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 4 * dpr, 0, Math.PI * 2);
        ctx.fill();
      });
      const lbl = `${distUm.toFixed(3)} um`;
      ctx.font = `bold ${11 * dpr}px ui-monospace, Consolas, monospace`;
      const tw = ctx.measureText(lbl).width;
      const mx = (a.x + b.x) * 0.5;
      const my = (a.y + b.y) * 0.5;
      ctx.fillStyle = "#ffe4e6";
      ctx.strokeStyle = "#e11d48";
      ctx.lineWidth = 1 * dpr;
      ctx.fillRect(mx - tw * 0.5 - 4 * dpr, my - 14 * dpr, tw + 8 * dpr, 16 * dpr);
      ctx.strokeRect(mx - tw * 0.5 - 4 * dpr, my - 14 * dpr, tw + 8 * dpr, 16 * dpr);
      ctx.fillStyle = "#881337";
      ctx.fillText(lbl, mx - tw * 0.5, my - 2 * dpr);
      ctx.restore();
    }
  }

  function hitTest(wx, wy) {
    if (!data) return null;
    const scale = getScale();
    const pinTol = (12 * (window.devicePixelRatio || 1)) / scale;
    let bestPin = null;
    let bestD2 = pinTol * pinTol;
    for (const p of data.pins) {
      const d2 = (wx - p.x) ** 2 + (wy - p.y) ** 2;
      if (d2 <= bestD2) {
        bestD2 = d2;
        bestPin = { kind: "pin", name: p.name, bbox: { x0: p.x - pinTol, y0: p.y - pinTol, x1: p.x + pinTol, y1: p.y + pinTol }, details: p.details };
      }
    }
    if (bestPin) return bestPin;
    for (let i = data.components.length - 1; i >= 0; i--) {
      const c = data.components[i];
      const b = c.bbox;
      if (wx >= b.x0 && wx <= b.x1 && wy >= b.y0 && wy <= b.y1) {
        return { kind: "component", name: c.inst, bbox: b, details: c.details };
      }
    }
    return null;
  }

  function snapPoint(wx, wy) {
    if (!data || !snapCheck.checked) return [wx, wy];
    const scale = getScale();
    const tol = (18 * (window.devicePixelRatio || 1)) / scale;
    let best = [wx, wy];
    let bestD2 = tol * tol;
    let foundVertex = false;

    for (const p of data.pins) {
      const d2 = (wx - p.x) ** 2 + (wy - p.y) ** 2;
      if (d2 < bestD2) {
        bestD2 = d2;
        best = [p.x, p.y];
        foundVertex = true;
      }
    }
    for (const c of data.components) {
      const b = c.bbox;
      for (const [cx, cy] of [[b.x0, b.y0], [b.x1, b.y0], [b.x1, b.y1], [b.x0, b.y1]]) {
        const d2 = (wx - cx) ** 2 + (wy - cy) ** 2;
        if (d2 < bestD2) {
          bestD2 = d2;
          best = [cx, cy];
          foundVertex = true;
        }
      }
    }
    if (foundVertex) return best;

    for (const c of data.components) {
      const b = c.bbox;
      if (wx >= b.x0 - tol && wx <= b.x1 + tol && wy >= b.y0 - tol && wy <= b.y1 + tol) {
        for (const bx of [b.x0, b.x1]) {
          const cy = Math.max(b.y0, Math.min(b.y1, wy));
          const d2 = (wx - bx) ** 2 + (wy - cy) ** 2;
          if (d2 < bestD2) { bestD2 = d2; best = [bx, cy]; }
        }
        for (const by of [b.y0, b.y1]) {
          const cx = Math.max(b.x0, Math.min(b.x1, wx));
          const d2 = (wx - cx) ** 2 + (wy - by) ** 2;
          if (d2 < bestD2) { bestD2 = d2; best = [cx, by]; }
        }
      }
    }
    return best;
  }

  function populateUI() {
    const m = data.report.metrics;
    const cards = [
      ["Design", m.design || "-"],
      ["Die Area", `${m.die_area_mm2.toFixed(5)} mm²`],
      ["Macro Util", `${m.macro_utilization_pct.toFixed(2)}%`],
      ["Macros / StdCells", `${m.macro_count} / ${m.stdcell_count}`],
      ["Placed / Fixed / Unpl", `${m.placed_count} / ${m.fixed_count} / ${m.unplaced_count}`],
      ["Pins (In / Out)", `${m.total_pins} (${m.pins_by_direction.INPUT || 0} / ${m.pins_by_direction.OUTPUT || 0})`],
      ["Errors / Warnings", `${data.report.summary.errors} / ${data.report.summary.warnings}`],
      ["Units", `1 um = ${data.units} DBU`],
    ];
    metricsGrid.innerHTML = cards
      .map(([lbl, val]) => `<div class="metric-card"><div class="metric-label">${lbl}</div><div class="metric-val">${val}</div></div>`)
      .join("");

    issuesList.innerHTML = "";
    if (!data.report.issues.length) {
      const li = document.createElement("li");
      li.className = "issue-item PASS";
      li.textContent = "PASS: No floorplan issues detected.";
      issuesList.appendChild(li);
    } else {
      data.report.issues.forEach((iss) => {
        const li = document.createElement("li");
        li.className = `issue-item ${iss.severity}`;
        li.textContent = `[${iss.severity}] ${iss.code}: ${iss.message}`;
        if (iss.rect_dbu) {
          li.addEventListener("click", () => {
            const [x0, y0, x1, y1] = iss.rect_dbu;
            const pad = Math.max(x1 - x0, y1 - y0, data.units * 40);
            setBounds({ x0: x0 - pad, y0: y0 - pad, x1: x1 + pad, y1: y1 + pad }, 0.1, 0.1);
          });
        }
        issuesList.appendChild(li);
      });
    }

    // Layers
    semanticLayersEl.innerHTML = "";
    LAYER_LABELS.forEach(([key, label]) => {
      const lbl = document.createElement("label");
      lbl.className = "layer-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = visibility[key];
      cb.addEventListener("change", () => {
        visibility[key] = cb.checked;
        render();
      });
      lbl.appendChild(cb);
      lbl.appendChild(document.createTextNode(label));
      semanticLayersEl.appendChild(lbl);
    });

    metalLayersEl.innerHTML = "";
    if (!data.available_layers.length) {
      metalLayersEl.textContent = "(No metal layers)";
    } else {
      data.available_layers.forEach((lay) => {
        const lbl = document.createElement("label");
        lbl.className = "layer-item";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = !visibility.hidden_metals.has(lay);
        cb.addEventListener("change", () => {
          if (cb.checked) visibility.hidden_metals.delete(lay);
          else visibility.hidden_metals.add(lay);
          render();
        });
        const dot = document.createElement("span");
        dot.className = "metal-dot";
        dot.style.background = data.layer_colors[lay] || "#64748b";
        lbl.appendChild(cb);
        lbl.appendChild(dot);
        lbl.appendChild(document.createTextNode(lay));
        metalLayersEl.appendChild(lbl);
      });
    }

    updateSearchResults();
    statusBar.textContent = `Design: ${data.design} | 1um=${data.units} DBU | Macros=${m.macro_count} | Pins=${m.total_pins} | Errors=${data.report.summary.errors} Warnings=${data.report.summary.warnings}`;
  }

  function applyFloorplanData(payload) {
    if (payload.error) {
      showError(payload.error);
      return;
    }
    showError("");
    data = payload;
    selectedName = null;
    rulerP1 = null;
    rulerP2 = null;
    visibility.hidden_metals.clear();
    populateUI();
    setBounds(data.full_bounds, 0.06, 0.08);
  }

  function updateSearchResults() {
    searchResults.innerHTML = "";
    if (!data || !searchQuery) return;
    const matches = [];
    data.components.forEach((c) => {
      if (matchesQuery(c.inst, searchQuery) || matchesQuery(c.cell, searchQuery)) {
        matches.push({ kind: "comp", name: c.inst, bbox: c.bbox, details: c.details });
      }
    });
    data.pins.forEach((p) => {
      if (matchesQuery(p.name, searchQuery)) {
        matches.push({ kind: "pin", name: p.name, bbox: { x0: p.x, y0: p.y, x1: p.x, y1: p.y }, details: p.details });
      }
    });
    matches.slice(0, 200).forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.name;
      opt.textContent = `[${m.kind}] ${m.name}`;
      opt.dataset.bbox = JSON.stringify(m.bbox);
      opt.dataset.details = JSON.stringify(m.details);
      searchResults.appendChild(opt);
    });
  }

  // Events: Upload & Samples
  uploadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!defInput.files.length || !lefInput.files.length) {
      showError("Please select a DEF file and at least one LEF file.");
      return;
    }
    const fd = new FormData();
    fd.append("def_file", defInput.files[0]);
    for (const f of lefInput.files) fd.append("lef_files", f);
    statusBar.textContent = "Uploading and analyzing DEF/LEF...";
    try {
      const res = await fetch("/api/analyze", { method: "POST", body: fd });
      const payload = await res.json();
      applyFloorplanData(payload);
    } catch (err) {
      showError(String(err));
    }
  });

  async function loadSample(name) {
    if (!name) return;
    statusBar.textContent = `Loading sample '${name}'...`;
    try {
      const res = await fetch(`/api/sample?name=${encodeURIComponent(name)}`);
      const payload = await res.json();
      applyFloorplanData(payload);
    } catch (err) {
      showError(String(err));
    }
  }

  loadSampleBtn.addEventListener("click", () => loadSample(sampleSelect.value));

  // Search
  function triggerSearch() {
    searchQuery = searchInput.value.trim();
    updateSearchResults();
    render();
  }
  searchBtn.addEventListener("click", triggerSearch);
  searchInput.addEventListener("keydown", (e) => { if (e.key === "Enter") triggerSearch(); });
  clearSearchBtn.addEventListener("click", () => {
    searchInput.value = "";
    searchQuery = "";
    searchResults.innerHTML = "";
    render();
  });
  searchResults.addEventListener("change", () => {
    const opt = searchResults.selectedOptions[0];
    if (!opt) return;
    selectedName = opt.value;
    const bbox = JSON.parse(opt.dataset.bbox);
    const details = JSON.parse(opt.dataset.details);
    inspectorPre.textContent = Object.entries(details).map(([k, v]) => `${k}: ${v}`).join("\n");
    document.querySelector('.tab-btn[data-tab="inspectorTab"]').click();
    const pad = Math.max(bbox.x1 - bbox.x0, bbox.y1 - bbox.y0, data.units * 40);
    setBounds({ x0: bbox.x0 - pad, y0: bbox.y0 - pad, x1: bbox.x1 + pad, y1: bbox.y1 + pad }, 0.3, 0.3);
  });

  // Toolbar controls
  rulerBtn.addEventListener("click", () => {
    rulerMode = !rulerMode;
    rulerP1 = null;
    rulerP2 = null;
    rulerBtn.textContent = `Ruler: ${rulerMode ? "ON" : "OFF"}`;
    rulerBtn.classList.toggle("active", rulerMode);
    render();
  });

  fitDieBtn.addEventListener("click", () => {
    if (data) setBounds(data.die_bounds, 0.06, 0.08);
  });

  resetBtn.addEventListener("click", () => {
    if (data) setBounds(data.full_bounds, 0.06, 0.08);
  });

  zoomSelBtn.addEventListener("click", () => {
    if (!data || !selectedName) return;
    const c = data.components.find((x) => x.inst === selectedName);
    if (c) {
      setBounds(c.bbox, 0.5, 0.5);
      return;
    }
    const p = data.pins.find((x) => x.name === selectedName);
    if (p) {
      const r = data.units * 40;
      setBounds({ x0: p.x - r, y0: p.y - r, x1: p.x + r, y1: p.y + r }, 0.2, 0.2);
    }
  });

  exportPngBtn.addEventListener("click", () => {
    const a = document.createElement("a");
    a.download = `${(data && data.design) || "floorplan"}_web.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
  });

  // Canvas interactions: scroll zoom, drag pan, click inspect / ruler
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());

  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (!data) return;
    const rect = canvas.getBoundingClientRect();
    const w = screenToWorld(e.clientX - rect.left, e.clientY - rect.top);
    const factor = e.deltaY < 0 ? 1 / 1.18 : 1.18;
    view = {
      x0: w.x - (w.x - view.x0) * factor,
      x1: w.x + (view.x1 - w.x) * factor,
      y0: w.y - (w.y - view.y0) * factor,
      y1: w.y + (view.y1 - w.y) * factor,
    };
    render();
  }, { passive: false });

  canvas.addEventListener("mousedown", (e) => {
    if (!data) return;
    if (e.button === 0 || e.button === 1 || e.button === 2) {
      panState = {
        active: true,
        moved: false,
        button: e.button,
        startX: e.clientX,
        startY: e.clientY,
        startView: { ...view },
      };
    }
  });

  window.addEventListener("mousemove", (e) => {
    if (!data) return;
    const rect = canvas.getBoundingClientRect();
    if (panState.active) {
      const dx = e.clientX - panState.startX;
      const dy = e.clientY - panState.startY;
      if (Math.hypot(dx, dy) > 4 || panState.button !== 0) {
        panState.moved = true;
        const dpr = window.devicePixelRatio || 1;
        const scale = getScale();
        const wxShift = (dx * dpr) / scale;
        const wyShift = (dy * dpr) / scale;
        view = {
          x0: panState.startView.x0 - wxShift,
          x1: panState.startView.x1 - wxShift,
          y0: panState.startView.y0 + wyShift,
          y1: panState.startView.y1 + wyShift,
        };
        render();
        return;
      }
    }
    if (e.target === canvas) {
      const w = screenToWorld(e.clientX - rect.left, e.clientY - rect.top);
      if (rulerMode && rulerP1 && !rulerP2) {
        rulerP2 = snapPoint(w.x, w.y);
        render();
        rulerP2 = null;
        return;
      }
      const hit = hitTest(w.x, w.y);
      const hover = hit ? ` | ${hit.kind}: ${hit.name}` : "";
      statusBar.textContent = `Cursor: (${Math.round(w.x)}, ${Math.round(w.y)}) DBU | (${(w.x / data.units).toFixed(3)}, ${(w.y / data.units).toFixed(3)}) um${hover}`;
    }
  });

  window.addEventListener("mouseup", (e) => {
    if (!panState.active) return;
    const wasClick = !panState.moved && panState.button === 0 && e.target === canvas;
    panState.active = false;
    if (!wasClick || !data) return;

    const rect = canvas.getBoundingClientRect();
    const w = screenToWorld(e.clientX - rect.left, e.clientY - rect.top);

    if (rulerMode) {
      const snapped = snapPoint(w.x, w.y);
      if (!rulerP1 || (rulerP1 && rulerP2)) {
        rulerP1 = snapped;
        rulerP2 = null;
        statusBar.textContent = `Ruler start: (${Math.round(snapped[0])}, ${Math.round(snapped[1])}) DBU — click destination`;
        render();
      } else {
        rulerP2 = snapped;
        const dx = Math.abs(rulerP2[0] - rulerP1[0]);
        const dy = Math.abs(rulerP2[1] - rulerP1[1]);
        const dist = Math.hypot(dx, dy);
        const u = data.units;
        inspectorPre.textContent =
          `Ruler Measurement:\n` +
          `  P1: (${Math.round(rulerP1[0])}, ${Math.round(rulerP1[1])}) DBU (${(rulerP1[0]/u).toFixed(3)}, ${(rulerP1[1]/u).toFixed(3)}) um\n` +
          `  P2: (${Math.round(rulerP2[0])}, ${Math.round(rulerP2[1])}) DBU (${(rulerP2[0]/u).toFixed(3)}, ${(rulerP2[1]/u).toFixed(3)}) um\n` +
          `  dX: ${(dx/u).toFixed(3)} um (${Math.round(dx)} DBU)\n` +
          `  dY: ${(dy/u).toFixed(3)} um (${Math.round(dy)} DBU)\n` +
          `  Distance: ${(dist/u).toFixed(3)} um (${Math.round(dist)} DBU)`;
        statusBar.textContent = `Ruler: ${(dist/u).toFixed(3)} um (dX=${(dx/u).toFixed(3)}, dY=${(dy/u).toFixed(3)} um)`;
        render();
      }
      return;
    }

    const hit = hitTest(w.x, w.y);
    if (hit) {
      selectedName = hit.name;
      inspectorPre.textContent = Object.entries(hit.details).map(([k, v]) => `${k}: ${v}`).join("\n");
      document.querySelector('.tab-btn[data-tab="inspectorTab"]').click();
      render();
    }
  });

  window.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
    if (e.key === "r" || e.key === "R") {
      if (data) setBounds(data.full_bounds, 0.06, 0.08);
    } else if (e.key === "Escape") {
      rulerP1 = null;
      rulerP2 = null;
      render();
    }
  });

  // Init: discover samples and auto-load first sample
  async function init() {
    resizeCanvas();
    try {
      const res = await fetch("/api/samples");
      const json = await res.json();
      sampleSelect.innerHTML = "";
      if (json.samples && json.samples.length) {
        json.samples.forEach((s) => {
          const opt = document.createElement("option");
          opt.value = s.id;
          opt.textContent = s.label;
          sampleSelect.appendChild(opt);
        });
        await loadSample(json.samples[0].id);
      } else {
        sampleSelect.innerHTML = '<option value="">No built-in samples</option>';
      }
    } catch (err) {
      showError(String(err));
    }
  }

  init();
})();

(() => {
  const glCanvas = document.getElementById("glCanvas");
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
  const diffBtn = document.getElementById("diffBtn");
  const clearDiffBtn = document.getElementById("clearDiffBtn");
  const modalClearDiffBtn = document.getElementById("modalClearDiffBtn");
  const guideInput = document.getElementById("guideInput");
  const apiTokenInput = document.getElementById("apiTokenInput");
  const diffModal = document.getElementById("diffModal");
  const closeDiffBtn = document.getElementById("closeDiffBtn");
  const diffDoneBtn = document.getElementById("diffDoneBtn");
  const diffForm = document.getElementById("diffForm");
  const diffBeforeInput = document.getElementById("diffBeforeInput");
  const diffAfterInput = document.getElementById("diffAfterInput");
  const diffLefInput = document.getElementById("diffLefInput");
  const runDiffBtn = document.getElementById("runDiffBtn");
  const diffStatus = document.getElementById("diffStatus");
  const diffError = document.getElementById("diffError");
  const diffResults = document.getElementById("diffResults");
  const exportPngBtn = document.getElementById("exportPngBtn");
  const quickstartBtn = document.getElementById("quickstartBtn");
  const quickstartModal = document.getElementById("quickstartModal");
  const closeQuickstartBtn = document.getElementById("closeQuickstartBtn");
  const quickstartDoneBtn = document.getElementById("quickstartDoneBtn");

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
  const loadingOverlay = document.getElementById("loadingOverlay");
  const loadingProgressBar = document.getElementById("loadingProgressBar");
  const loadingLabel = document.getElementById("loadingLabel");

  let data = null;
  let guideOverlay = null;
  let diffOverlay = null;
  let view = { x0: 0, y0: 0, x1: 1000, y1: 1000 };
  let selectedName = null;
  let searchQuery = "";
  let qaSeverityFilter = "ALL";
  let rulerMode = false;
  let rulerP1 = null;
  let rulerP2 = null;
  let panState = { active: false, moved: false, startX: 0, startY: 0, startView: null };
  let touchState = {
    mode: "none",
    moved: false,
    startX: 0,
    startY: 0,
    startView: null,
    startDist: 0,
    startMidWorld: null,
  };
  let sceneRequestSeq = 0;

  // WebGL2 instanced renderer state
  let gl = null;
  let glReady = false;
  let glHasData = false;
  let glProgram = null;
  let glVao = null;
  let glInstanceBuffer = null;
  let glInstanceCount = 0;
  let glUniforms = {};

  function useWebGL() {
    return glReady && glHasData;
  }

  function rendererModeLabel() {
    return useWebGL() ? "WebGL2" : "Canvas2D";
  }

  function compileShader(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      const info = gl.getShaderInfoLog(shader);
      gl.deleteShader(shader);
      throw new Error(`Shader compile error: ${info}`);
    }
    return shader;
  }

  function initWebGL2() {
    if (!glCanvas) return;
    try {
      gl = glCanvas.getContext("webgl2", {
        antialias: true,
        preserveDrawingBuffer: true,
        alpha: false,
      });
      if (!gl) return;

      const vsSource = `#version 300 es
        layout(location = 0) in vec2 a_corner;
        layout(location = 1) in vec4 a_rect;
        layout(location = 2) in vec4 a_meta;

        uniform vec2 u_center;
        uniform float u_scale;
        uniform vec2 u_resolution;
        uniform float u_showPlaced;
        uniform float u_showFixed;
        uniform float u_showUnplaced;
        uniform float u_showStdcells;

        out vec2 v_uv;
        out vec2 v_sizePx;
        flat out float v_status;
        flat out float v_isStd;

        void main() {
          float status = a_meta.x;
          float isStd = a_meta.w;
          bool show = false;
          if (status > 2.5 && status < 3.5) {
            show = (u_showUnplaced > 0.5);
          } else if (isStd > 0.5 || status > 3.5) {
            show = (u_showStdcells > 0.5);
          } else if (status > 0.5 && status < 1.5) {
            show = (u_showFixed > 0.5);
          } else {
            show = (u_showPlaced > 0.5);
          }

          if (!show) {
            gl_Position = vec4(2.0, 2.0, 0.0, 1.0);
            v_uv = vec2(0.0);
            v_sizePx = vec2(0.0);
            v_status = status;
            v_isStd = isStd;
            return;
          }

          vec2 rectCenter = (a_rect.xy + a_rect.zw) * 0.5;
          vec2 halfSize = (a_rect.zw - a_rect.xy) * 0.5;
          vec2 sizePx = (a_rect.zw - a_rect.xy) * u_scale;
          vec2 clampedHalfWorld = max(halfSize, vec2(0.5) / max(u_scale, 1e-9));
          vec2 worldPos = rectCenter + (a_corner * 2.0 - 1.0) * clampedHalfWorld;
          vec2 ndc = ((worldPos - u_center) * u_scale) / max(u_resolution * 0.5, vec2(1.0));
          gl_Position = vec4(ndc, 0.0, 1.0);

          v_uv = a_corner;
          v_sizePx = max(sizePx, vec2(1.0));
          v_status = status;
          v_isStd = isStd;
        }
      `;

      const fsSource = `#version 300 es
        precision highp float;

        in vec2 v_uv;
        in vec2 v_sizePx;
        flat in float v_status;
        flat in float v_isStd;

        out vec4 fragColor;

        void main() {
          vec4 fillCol;
          vec4 borderCol;
          bool dashed = false;

          if (v_status > 2.5 && v_status < 3.5) {
            // UNPLACED: translucent red fill + darker red dashed border
            fillCol = vec4(0.839, 0.153, 0.157, 0.35);
            borderCol = vec4(0.706, 0.110, 0.114, 0.95);
            dashed = true;
          } else if (v_isStd > 0.5 || v_status > 3.5) {
            // STDCELL: soft emerald fill + subtle border
            fillCol = vec4(0.525, 0.937, 0.675, 0.45);
            borderCol = vec4(0.133, 0.773, 0.369, 0.80);
          } else if (v_status > 0.5 && v_status < 1.5) {
            // FIXED: translucent blue fill + darker blue border
            fillCol = vec4(0.122, 0.467, 0.706, 0.55);
            borderCol = vec4(0.078, 0.314, 0.510, 0.95);
          } else if (v_status > 1.5 && v_status < 2.5) {
            // COVER: translucent cyan fill + darker cyan border
            fillCol = vec4(0.090, 0.745, 0.812, 0.55);
            borderCol = vec4(0.043, 0.525, 0.584, 0.95);
          } else {
            // PLACED: translucent green fill + darker green border
            fillCol = vec4(0.173, 0.627, 0.173, 0.55);
            borderCol = vec4(0.118, 0.451, 0.118, 0.95);
          }

          vec2 px = v_uv * v_sizePx;
          float distEdge = min(min(px.x, v_sizePx.x - px.x), min(px.y, v_sizePx.y - px.y));
          float borderWidth = (v_isStd > 0.5 || v_status > 3.5) ? 0.9 : 1.3;

          if (min(v_sizePx.x, v_sizePx.y) > 2.5 && distEdge < borderWidth) {
            if (dashed && mod(px.x + px.y, 10.0) > 6.0) {
              fragColor = fillCol;
            } else {
              fragColor = borderCol;
            }
          } else {
            fragColor = fillCol;
          }
        }
      `;

      const vs = compileShader(gl.VERTEX_SHADER, vsSource);
      const fs = compileShader(gl.FRAGMENT_SHADER, fsSource);
      glProgram = gl.createProgram();
      gl.attachShader(glProgram, vs);
      gl.attachShader(glProgram, fs);
      gl.linkProgram(glProgram);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      if (!gl.getProgramParameter(glProgram, gl.LINK_STATUS)) {
        throw new Error(`Program link error: ${gl.getProgramInfoLog(glProgram)}`);
      }

      glUniforms = {
        u_center: gl.getUniformLocation(glProgram, "u_center"),
        u_scale: gl.getUniformLocation(glProgram, "u_scale"),
        u_resolution: gl.getUniformLocation(glProgram, "u_resolution"),
        u_showPlaced: gl.getUniformLocation(glProgram, "u_showPlaced"),
        u_showFixed: gl.getUniformLocation(glProgram, "u_showFixed"),
        u_showUnplaced: gl.getUniformLocation(glProgram, "u_showUnplaced"),
        u_showStdcells: gl.getUniformLocation(glProgram, "u_showStdcells"),
      };

      glVao = gl.createVertexArray();
      gl.bindVertexArray(glVao);

      const quadVerts = new Float32Array([
        0, 0,
        1, 0,
        1, 1,
        0, 0,
        1, 1,
        0, 1,
      ]);
      const quadBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, quadBuf);
      gl.bufferData(gl.ARRAY_BUFFER, quadVerts, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      gl.vertexAttribDivisor(0, 0);

      glInstanceBuffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, glInstanceBuffer);
      const stride = 8 * 4; // 8 float32 per component
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, stride, 0);
      gl.vertexAttribDivisor(1, 1);

      gl.enableVertexAttribArray(2);
      gl.vertexAttribPointer(2, 4, gl.FLOAT, false, stride, 16);
      gl.vertexAttribDivisor(2, 1);

      gl.bindVertexArray(null);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.clearColor(1.0, 1.0, 1.0, 1.0);
      glReady = true;
    } catch (err) {
      console.warn("WebGL2 unavailable, falling back to Canvas2D:", err);
      gl = null;
      glReady = false;
    }
  }

  function clearGLCanvas() {
    if (!gl || !glReady) return;
    gl.viewport(0, 0, glCanvas.width, glCanvas.height);
    gl.clearColor(1.0, 1.0, 1.0, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT);
  }

  function renderWebGL() {
    if (!useWebGL()) {
      clearGLCanvas();
      return;
    }
    gl.viewport(0, 0, glCanvas.width, glCanvas.height);
    gl.clearColor(1.0, 1.0, 1.0, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    if (glInstanceCount <= 0) return;

    const scale = getScale();
    const cx = (view.x0 + view.x1) * 0.5;
    const cy = (view.y0 + view.y1) * 0.5;

    gl.useProgram(glProgram);
    gl.uniform2f(glUniforms.u_center, cx, cy);
    gl.uniform1f(glUniforms.u_scale, scale);
    gl.uniform2f(glUniforms.u_resolution, glCanvas.width, glCanvas.height);
    gl.uniform1f(glUniforms.u_showPlaced, visibility.placed ? 1.0 : 0.0);
    gl.uniform1f(glUniforms.u_showFixed, visibility.fixed ? 1.0 : 0.0);
    gl.uniform1f(glUniforms.u_showUnplaced, visibility.unplaced ? 1.0 : 0.0);
    gl.uniform1f(glUniforms.u_showStdcells, visibility.stdcells ? 1.0 : 0.0);

    gl.bindVertexArray(glVao);
    gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, glInstanceCount);
    gl.bindVertexArray(null);
  }

  async function loadSceneBinary(binaryUrl, reqSeq, fallbackCount) {
    if (!glReady || !binaryUrl) {
      if (reqSeq === sceneRequestSeq) setLoading(false);
      return;
    }
    setLoading(true, "Streaming WebGL2 geometry buffer...");
    try {
      const res = await fetch(binaryUrl);
      if (!res.ok) throw new Error(`Binary fetch failed: HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      if (reqSeq !== sceneRequestSeq) return;
      const floats = new Float32Array(buf);
      const count = Math.floor(floats.length / 8);
      if (count < 0) return;
      gl.bindBuffer(gl.ARRAY_BUFFER, glInstanceBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, floats, gl.STATIC_DRAW);
      glInstanceCount = count;
      glHasData = true;
      render();
      if (data && data.report) {
        const m = data.report.metrics;
        const shownCount = data.component_count || fallbackCount || count;
        statusBar.textContent = `[${rendererModeLabel()}] Design: ${data.design} | 1um=${data.units} DBU | Macros=${m.macro_count} | Instances=${shownCount} | Pins=${m.total_pins} | Errors=${data.report.summary.errors} Warnings=${data.report.summary.warnings}`;
      }
    } catch (err) {
      if (reqSeq !== sceneRequestSeq) return;
      console.warn("Binary scene load failed, using Canvas2D fallback:", err);
      glHasData = false;
      glInstanceCount = 0;
      render();
    } finally {
      if (reqSeq === sceneRequestSeq) setLoading(false);
    }
  }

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
    density_heatmap: false,
    congestion_guide: true,
    tracks: false,
    specialnets: true,
    routed_nets: true,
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
    ["density_heatmap", "Density Heatmap"],
    ["congestion_guide", "Congestion Guide"],
    ["tracks", "Routing Tracks"],
    ["specialnets", "SpecialNets (PDN)"],
    ["routed_nets", "Routed Signal Wires"],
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

  // QA severity filter buttons
  document.querySelectorAll(".filter-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      qaSeverityFilter = btn.dataset.severity || "ALL";
      renderIssuesList();
      render();
    });
  });

  // Quickstart modal
  function openQuickstart() {
    if (quickstartModal) quickstartModal.classList.remove("hidden");
  }
  function closeQuickstart() {
    if (quickstartModal) quickstartModal.classList.add("hidden");
  }
  if (quickstartBtn) quickstartBtn.addEventListener("click", openQuickstart);
  if (closeQuickstartBtn) closeQuickstartBtn.addEventListener("click", closeQuickstart);
  if (quickstartDoneBtn) quickstartDoneBtn.addEventListener("click", closeQuickstart);
  if (quickstartModal) {
    quickstartModal.addEventListener("click", (e) => {
      if (e.target === quickstartModal) closeQuickstart();
    });
  }

  // Optional API Token (persisted in sessionStorage)
  const API_TOKEN_STORAGE_KEY = "def_lef_api_token";
  if (apiTokenInput) {
    try {
      const savedToken = sessionStorage.getItem(API_TOKEN_STORAGE_KEY);
      if (savedToken) apiTokenInput.value = savedToken;
    } catch (_err) {
      // Ignore storage access errors
    }
    apiTokenInput.addEventListener("input", () => {
      try {
        const val = apiTokenInput.value.trim();
        if (val) sessionStorage.setItem(API_TOKEN_STORAGE_KEY, val);
        else sessionStorage.removeItem(API_TOKEN_STORAGE_KEY);
      } catch (_err) {
        // Ignore storage access errors
      }
    });
  }

  function authHeaders() {
    const token = apiTokenInput ? apiTokenInput.value.trim() : "";
    return token ? { "X-API-Token": token } : {};
  }

  function syncClearDiffButtons() {
    const hasDiff = Boolean(diffOverlay && diffOverlay.length);
    if (clearDiffBtn) clearDiffBtn.classList.toggle("hidden", !hasDiff);
    if (modalClearDiffBtn) modalClearDiffBtn.classList.toggle("hidden", !hasDiff);
  }

  function clearDiffOverlay() {
    diffOverlay = null;
    syncClearDiffButtons();
    render();
    statusBar.textContent = "Cleared floorplan diff overlay.";
  }

  if (clearDiffBtn) clearDiffBtn.addEventListener("click", clearDiffOverlay);
  if (modalClearDiffBtn) modalClearDiffBtn.addEventListener("click", clearDiffOverlay);

  // Diff DEFs modal
  function openDiffModal() {
    if (diffModal) diffModal.classList.remove("hidden");
  }
  function closeDiffModal() {
    if (diffModal) diffModal.classList.add("hidden");
  }
  if (diffBtn) diffBtn.addEventListener("click", openDiffModal);
  if (closeDiffBtn) closeDiffBtn.addEventListener("click", closeDiffModal);
  if (diffDoneBtn) diffDoneBtn.addEventListener("click", closeDiffModal);
  if (diffModal) {
    diffModal.addEventListener("click", (e) => {
      if (e.target === diffModal) closeDiffModal();
    });
  }

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatSigned(val, decimals = 2, suffix = "") {
    if (typeof val !== "number" || Number.isNaN(val)) return String(val ?? "0");
    const sign = val > 0 ? "+" : "";
    return `${sign}${val.toFixed(decimals)}${suffix}`;
  }

  function renderDiffResults(payload) {
    if (!diffResults) return;
    const summary = payload.summary || payload;
    const movedList = Array.isArray(payload.moved_macros)
      ? payload.moved_macros
      : (Array.isArray(payload.moved) ? payload.moved : []);
    const flippedList = Array.isArray(payload.orientation_flips)
      ? payload.orientation_flips
      : (Array.isArray(payload.flipped_macros) ? payload.flipped_macros : []);

    const movedCount = summary.moved_count ?? summary.moved_macros_count ?? movedList.length;
    const flipCount = summary.orientation_flip_count ?? summary.orientation_flips_count ?? summary.flipped_count ?? flippedList.length;

    let pinDelta = summary.pin_delta ?? payload.pin_delta;
    if (pinDelta === undefined && payload.pins && typeof payload.pins === "object") {
      pinDelta = payload.pins.delta ?? payload.pins.count_delta;
    }
    if (pinDelta === undefined) pinDelta = 0;

    let utilDelta = summary.utilization_delta_pct ?? summary.util_delta_pct ?? payload.utilization_delta_pct ?? payload.util_delta_pct;
    if (utilDelta === undefined && payload.metrics && typeof payload.metrics === "object") {
      utilDelta = payload.metrics.macro_utilization_delta_pct ?? payload.metrics.utilization_delta_pct;
    }
    const utilDisplay = typeof utilDelta === "number" ? formatSigned(utilDelta, 2, "%") : String(utilDelta ?? "0.00%");
    const pinDisplay = typeof pinDelta === "number" ? formatSigned(pinDelta, 0, "") : String(pinDelta);

    const cardsHtml = [
      ["Moved Macros", movedCount],
      ["Orientation Flips", flipCount],
      ["Pin Delta", pinDisplay],
      ["Utilization Delta", utilDisplay],
    ].map(([lbl, val]) => `<div class="metric-card"><div class="metric-label">${escapeHtml(lbl)}</div><div class="metric-val">${escapeHtml(val)}</div></div>`).join("");

    let html = `<div class="diff-metrics-grid">${cardsHtml}</div>`;

    if (movedList.length) {
      const rows = movedList.slice(0, 100).map((item) => {
        const name = item.inst || item.name || "-";
        const dx = item.dx_um !== undefined ? `${formatSigned(Number(item.dx_um), 3)} um` : (item.dx_dbu !== undefined ? `${formatSigned(Number(item.dx_dbu), 0)} DBU` : "-");
        const dy = item.dy_um !== undefined ? `${formatSigned(Number(item.dy_um), 3)} um` : (item.dy_dbu !== undefined ? `${formatSigned(Number(item.dy_dbu), 0)} DBU` : "-");
        const orient = item.before_orient && item.after_orient && item.before_orient !== item.after_orient
          ? `${item.before_orient} -> ${item.after_orient}`
          : (item.orient || "-");
        return `<tr><td>${escapeHtml(name)}</td><td>${escapeHtml(dx)}</td><td>${escapeHtml(dy)}</td><td>${escapeHtml(orient)}</td></tr>`;
      }).join("");
      html += `<div class="section-title">Moved Macros (${movedList.length}${movedList.length > 100 ? ", showing first 100" : ""})</div>`
        + `<div class="diff-table-wrap"><table class="diff-table"><thead><tr><th>Instance</th><th>dX</th><th>dY</th><th>Orientation</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    } else if (movedCount === 0 && flipCount === 0) {
      html += `<div class="diff-empty">No moved macros or orientation flips detected.</div>`;
    }

    if (flippedList.length) {
      const frows = flippedList.slice(0, 100).map((item) => {
        const name = item.inst || item.name || "-";
        const before = item.before_orient || item.before || "-";
        const after = item.after_orient || item.after || "-";
        return `<tr><td>${escapeHtml(name)}</td><td>${escapeHtml(before)}</td><td>${escapeHtml(after)}</td></tr>`;
      }).join("");
      html += `<div class="section-title">Orientation Flips (${flippedList.length}${flippedList.length > 100 ? ", showing first 100" : ""})</div>`
        + `<div class="diff-table-wrap"><table class="diff-table"><thead><tr><th>Instance</th><th>Before</th><th>After</th></tr></thead><tbody>${frows}</tbody></table></div>`;
    }

    diffResults.innerHTML = html;
    diffResults.classList.remove("hidden");
  }

  if (diffForm) {
    diffForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!diffBeforeInput.files.length || !diffAfterInput.files.length || !diffLefInput.files.length) {
        if (diffError) {
          diffError.textContent = "Please select Before DEF, After DEF, and at least one LEF file.";
          diffError.classList.remove("hidden");
        }
        return;
      }
      if (diffError) diffError.classList.add("hidden");
      if (diffResults) diffResults.classList.add("hidden");
      if (diffStatus) diffStatus.textContent = "Comparing floorplans...";
      if (runDiffBtn) runDiffBtn.disabled = true;

      const fd = new FormData();
      fd.append("before_def", diffBeforeInput.files[0]);
      fd.append("after_def", diffAfterInput.files[0]);
      for (const f of diffLefInput.files) fd.append("lef_files", f);

      try {
        const res = await fetch("/api/diff", { method: "POST", headers: authHeaders(), body: fd });
        const payload = await res.json();
        if (!res.ok || payload.error) {
          throw new Error(payload.error || `Diff failed (HTTP ${res.status})`);
        }
        renderDiffResults(payload);
        const movedList = Array.isArray(payload.moved_macros)
          ? payload.moved_macros
          : (Array.isArray(payload.moved) ? payload.moved : []);
        const u = (data && data.units) || 1;
        diffOverlay = movedList
          .map((item) => {
            const bx = item.before_x !== undefined && item.before_x !== null
              ? Number(item.before_x)
              : (item.before_x_um !== undefined && item.before_x_um !== null ? Number(item.before_x_um) * u : null);
            const by = item.before_y !== undefined && item.before_y !== null
              ? Number(item.before_y)
              : (item.before_y_um !== undefined && item.before_y_um !== null ? Number(item.before_y_um) * u : null);
            const ax = item.after_x !== undefined && item.after_x !== null
              ? Number(item.after_x)
              : (item.after_x_um !== undefined && item.after_x_um !== null ? Number(item.after_x_um) * u : null);
            const ay = item.after_y !== undefined && item.after_y !== null
              ? Number(item.after_y)
              : (item.after_y_um !== undefined && item.after_y_um !== null ? Number(item.after_y_um) * u : null);
            if (bx === null || by === null || ax === null || ay === null) return null;
            if (!Number.isFinite(bx) || !Number.isFinite(by) || !Number.isFinite(ax) || !Number.isFinite(ay)) return null;
            return {
              inst: item.inst || item.name || "",
              before_x: bx,
              before_y: by,
              after_x: ax,
              after_y: ay,
            };
          })
          .filter(Boolean);
        syncClearDiffButtons();
        render();
        if (diffStatus) diffStatus.textContent = "Done";
      } catch (err) {
        if (diffError) {
          diffError.textContent = String(err.message || err);
          diffError.classList.remove("hidden");
        }
        if (diffStatus) diffStatus.textContent = "";
      } finally {
        if (runDiffBtn) runDiffBtn.disabled = false;
      }
    });
  }

  function showError(msg) {
    if (!msg) {
      errorBanner.classList.add("hidden");
      errorBanner.textContent = "";
    } else {
      errorBanner.textContent = msg;
      errorBanner.classList.remove("hidden");
    }
  }

  function setLoading(active, msg = "Loading floorplan...", pct = null) {
    if (!loadingOverlay) return;
    if (active) {
      if (loadingLabel) loadingLabel.textContent = msg;
      if (loadingProgressBar) {
        if (typeof pct === "number" && !Number.isNaN(pct)) {
          const clamped = Math.max(0, Math.min(100, pct));
          loadingProgressBar.classList.add("determinate");
          loadingProgressBar.style.width = `${clamped}%`;
        } else {
          loadingProgressBar.classList.remove("determinate");
          loadingProgressBar.style.width = "";
        }
      }
      loadingOverlay.classList.remove("hidden");
    } else {
      if (loadingProgressBar) {
        loadingProgressBar.classList.remove("determinate");
        loadingProgressBar.style.width = "";
      }
      loadingOverlay.classList.add("hidden");
    }
  }

  function makeJobId() {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID().replace(/-/g, "").slice(0, 16);
    }
    return Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  }

  function startProgressPolling(jobId) {
    let stopped = false;
    const poll = async () => {
      if (stopped) return;
      try {
        const res = await fetch(`/api/progress/${encodeURIComponent(jobId)}`, { cache: "no-store" });
        if (!res.ok || stopped) return;
        const p = await res.json();
        const phase = p.phase || p.stage || p.message || "Analyzing DEF/LEF...";
        let pct = null;
        if (typeof p.percent === "number") pct = p.percent;
        else if (typeof p.pct === "number") pct = p.pct;
        else if (typeof p.progress === "number") pct = p.progress <= 1 ? p.progress * 100 : p.progress;
        setLoading(true, phase, pct);
        if (p.done || p.status === "done" || p.status === "error") {
          stopped = true;
          clearInterval(timer);
        }
      } catch (_err) {
        // Ignore transient polling failures
      }
    };
    const timer = setInterval(poll, 350);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }

  function resizeCanvas() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(1, Math.floor(rect.width * dpr));
    const h = Math.max(1, Math.floor(rect.height * dpr));
    canvas.width = w;
    canvas.height = h;
    if (glCanvas) {
      glCanvas.width = w;
      glCanvas.height = h;
    }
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

  function heatmapColor(t) {
    // Smooth blue -> green -> yellow -> red ramp with alpha
    const c = Math.max(0, Math.min(1, t));
    let r = 0, g = 0, b = 0;
    if (c < 0.33) {
      const k = c / 0.33;
      r = Math.round(30 + (34 - 30) * k);
      g = Math.round(90 + (197 - 90) * k);
      b = Math.round(235 + (94 - 235) * k);
    } else if (c < 0.66) {
      const k = (c - 0.33) / 0.33;
      r = Math.round(34 + (250 - 34) * k);
      g = Math.round(197 + (204 - 197) * k);
      b = Math.round(94 + (21 - 94) * k);
    } else {
      const k = (c - 0.66) / 0.34;
      r = Math.round(250 + (239 - 250) * k);
      g = Math.round(204 + (68 - 204) * k);
      b = Math.round(21 + (68 - 21) * k);
    }
    const alpha = (0.14 + 0.56 * c).toFixed(3);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function guideHeatmapColor(t) {
    // Translucent cyan -> violet -> magenta ramp for routing congestion guide
    const c = Math.max(0, Math.min(1, t));
    let r = 0, g = 0, b = 0;
    if (c < 0.5) {
      const k = c / 0.5;
      r = Math.round(6 + (139 - 6) * k);
      g = Math.round(182 + (92 - 182) * k);
      b = Math.round(212 + (246 - 212) * k);
    } else {
      const k = (c - 0.5) / 0.5;
      r = Math.round(139 + (192 - 139) * k);
      g = Math.round(92 + (38 - 92) * k);
      b = Math.round(246 + (211 - 246) * k);
    }
    const alpha = (0.14 + 0.52 * c).toFixed(3);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function drawCongestionGuide() {
    if (!guideOverlay || !guideOverlay.counts || !guideOverlay.nx || !guideOverlay.ny || !guideOverlay.max_count) return;
    const { nx, ny, counts, max_count } = guideOverlay;
    let bx0, by0, bx1, by1;
    if (Array.isArray(guideOverlay.bounds) && guideOverlay.bounds.length === 4) {
      [bx0, by0, bx1, by1] = guideOverlay.bounds;
    } else if (guideOverlay.bounds && typeof guideOverlay.bounds === "object") {
      bx0 = guideOverlay.bounds.x0;
      by0 = guideOverlay.bounds.y0;
      bx1 = guideOverlay.bounds.x1;
      by1 = guideOverlay.bounds.y1;
    } else if (data && data.die_bounds) {
      bx0 = data.die_bounds.x0;
      by0 = data.die_bounds.y0;
      bx1 = data.die_bounds.x1;
      by1 = data.die_bounds.y1;
    } else {
      return;
    }
    const cellW = (bx1 - bx0) / nx;
    const cellH = (by1 - by0) / ny;
    if (cellW <= 0 || cellH <= 0) return;

    const is2D = Array.isArray(counts[0]);
    for (let iy = 0; iy < ny; iy++) {
      const y0 = by0 + iy * cellH;
      const y1 = y0 + cellH;
      for (let ix = 0; ix < nx; ix++) {
        const val = is2D ? counts[iy][ix] : counts[iy * nx + ix];
        if (!val) continue;
        const x0 = bx0 + ix * cellW;
        const x1 = x0 + cellW;
        drawRect({ x0, y0, x1, y1 }, guideHeatmapColor(val / max_count), null);
      }
    }
  }

  function drawDiffOverlay(dpr) {
    if (!diffOverlay || !diffOverlay.length) return;
    const markerSize = Math.max(8 * dpr, 8);
    const arrowLen = 9 * dpr;
    ctx.save();
    diffOverlay.forEach((mv) => {
      const pBefore = worldToScreen(mv.before_x, mv.before_y);
      const pAfter = worldToScreen(mv.after_x, mv.after_y);
      const dx = pAfter.x - pBefore.x;
      const dy = pAfter.y - pBefore.y;

      // Dashed ghost box/marker at before-state position
      let bw = markerSize;
      let bh = markerSize;
      const matched = data && data.components ? data.components.find((c) => c.inst === mv.inst) : null;
      if (matched && matched.bbox) {
        const scale = getScale();
        bw = Math.max(markerSize, (matched.bbox.x1 - matched.bbox.x0) * scale);
        bh = Math.max(markerSize, (matched.bbox.y1 - matched.bbox.y0) * scale);
        ctx.save();
        ctx.setLineDash([5 * dpr, 3 * dpr]);
        ctx.fillStyle = "rgba(217, 70, 239, 0.14)";
        ctx.strokeStyle = "#a21caf";
        ctx.lineWidth = 1.6 * dpr;
        ctx.fillRect(pBefore.x, pBefore.y - bh, bw, bh);
        ctx.strokeRect(pBefore.x, pBefore.y - bh, bw, bh);
        ctx.restore();
      } else {
        ctx.save();
        ctx.setLineDash([4 * dpr, 3 * dpr]);
        ctx.fillStyle = "rgba(217, 70, 239, 0.22)";
        ctx.strokeStyle = "#a21caf";
        ctx.lineWidth = 1.6 * dpr;
        ctx.fillRect(pBefore.x - markerSize * 0.5, pBefore.y - markerSize * 0.5, markerSize, markerSize);
        ctx.strokeRect(pBefore.x - markerSize * 0.5, pBefore.y - markerSize * 0.5, markerSize, markerSize);
        ctx.restore();
      }

      // Directional arrow from before to after
      const dist = Math.hypot(dx, dy);
      if (dist > 2 * dpr) {
        const angle = Math.atan2(dy, dx);
        ctx.strokeStyle = "#db2777";
        ctx.fillStyle = "#db2777";
        ctx.lineWidth = 2 * dpr;
        ctx.beginPath();
        ctx.moveTo(pBefore.x, pBefore.y);
        ctx.lineTo(pAfter.x, pAfter.y);
        ctx.stroke();

        ctx.beginPath();
        ctx.moveTo(pAfter.x, pAfter.y);
        ctx.lineTo(pAfter.x - arrowLen * Math.cos(angle - Math.PI / 6), pAfter.y - arrowLen * Math.sin(angle - Math.PI / 6));
        ctx.lineTo(pAfter.x - arrowLen * Math.cos(angle + Math.PI / 6), pAfter.y - arrowLen * Math.sin(angle + Math.PI / 6));
        ctx.closePath();
        ctx.fill();
      }
    });
    ctx.restore();
  }

  function drawDensityHeatmap() {
    const dg = data.density_grid;
    if (!dg || !dg.nx || !dg.ny || !dg.bounds || !dg.counts || !dg.max_count) return;
    const { nx, ny, bounds, counts, max_count } = dg;
    const cellW = (bounds.x1 - bounds.x0) / nx;
    const cellH = (bounds.y1 - bounds.y0) / ny;
    for (let iy = 0; iy < ny; iy++) {
      const y0 = bounds.y0 + iy * cellH;
      const y1 = y0 + cellH;
      for (let ix = 0; ix < nx; ix++) {
        const val = counts[iy * nx + ix];
        if (!val) continue;
        const x0 = bounds.x0 + ix * cellW;
        const x1 = x0 + cellW;
        drawRect({ x0, y0, x1, y1 }, heatmapColor(val / max_count), null);
      }
    }
  }

  function drawTracks(dpr) {
    if (!data.tracks || !data.tracks.length) return;
    ctx.save();
    ctx.lineWidth = 0.75 * dpr;
    ctx.setLineDash([4 * dpr, 4 * dpr]);
    data.tracks.forEach((tr) => {
      const layers = tr.layers || [];
      const visibleLayers = layers.filter((l) => !visibility.hidden_metals.has(l));
      if (layers.length > 0 && visibleLayers.length === 0) return;
      const col = (visibleLayers.length && data.layer_colors[visibleLayers[0]]) || "#64748b";
      const p0 = worldToScreen(tr.x0, tr.y0);
      const p1 = worldToScreen(tr.x1, tr.y1);
      ctx.strokeStyle = col + "66";
      ctx.beginPath();
      ctx.moveTo(p0.x, p0.y);
      ctx.lineTo(p1.x, p1.y);
      ctx.stroke();
    });
    ctx.restore();
  }

  function drawRoutedNets(dpr) {
    if (!data.routed_nets || !data.routed_nets.length) return;
    data.routed_nets.forEach((rn) => {
      if (rn.layer && visibility.hidden_metals.has(rn.layer)) return;
      const col = (rn.layer && data.layer_colors[rn.layer]) || "#0284c7";
      drawRect(rn.rect, col + "bb", col, 0.5 * dpr);
    });
  }

  function drawPin1Tick(c, dpr) {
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

  function render() {
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    const glActive = useWebGL();

    if (glActive && data) {
      renderWebGL();
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    } else {
      clearGLCanvas();
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }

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

    // 4. Density Heatmap & Congestion Guide
    if (visibility.density_heatmap) {
      drawDensityHeatmap();
    }
    if (visibility.congestion_guide && guideOverlay) {
      drawCongestionGuide();
    }

    // 5. Routing Tracks
    if (visibility.tracks) {
      drawTracks(dpr);
    }

    // 6. SpecialNets (PDN)
    if (visibility.specialnets) {
      data.specialnets.forEach((sn) => {
        if (visibility.hidden_metals.has(sn.layer)) return;
        const col = data.layer_colors[sn.layer] || "#2563eb";
        drawRect(sn.rect, col + "66", col, 0.5 * dpr);
      });
    }

    // 7. Routed Signal Wires
    if (visibility.routed_nets) {
      drawRoutedNets(dpr);
    }

    // 8. Halos
    if (visibility.halos) {
      data.halos.forEach((h) => drawRect(h, null, "#f59e0b", 1.4 * dpr, [3 * dpr, 3 * dpr]));
    }

    // 9. Components (Canvas 2D fallback OR Pin-1 ticks on top of WebGL2 macros)
    if (!glActive) {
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
          drawPin1Tick(c, dpr);
        }
      });
    } else {
      data.components.forEach((c) => {
        if (c.is_stdcell) return;
        const show =
          (c.status === "UNPLACED" && visibility.unplaced) ||
          (c.status === "FIXED" && visibility.fixed) ||
          ((c.status === "PLACED" || c.status === "COVER") && visibility.placed);
        if (!show) return;
        drawPin1Tick(c, dpr);
      });
    }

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
        if (qaSeverityFilter !== "ALL" && iss.severity !== qaSeverityFilter) return;
        const [x0, y0, x1, y1] = iss.rect_dbu;
        const pad = Math.max(data.units * 2, 1);
        drawRect(
          { x0: x0 - pad, y0: y0 - pad, x1: x1 + pad, y1: y1 + pad },
          null,
          iss.severity === "WARNING" ? "#f59e0b" : "#ef4444",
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

    // 14. Diff overlay (ghost boxes + movement arrows)
    if (diffOverlay && diffOverlay.length) {
      drawDiffOverlay(dpr);
    }

    // 15. Ruler overlay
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

  function renderIssuesList() {
    issuesList.innerHTML = "";
    if (!data) return;
    const allIssues = data.report.issues || [];
    const filtered = qaSeverityFilter === "ALL"
      ? allIssues
      : allIssues.filter((iss) => iss.severity === qaSeverityFilter);

    if (!allIssues.length) {
      const li = document.createElement("li");
      li.className = "issue-item PASS";
      li.textContent = "PASS: No floorplan issues detected.";
      issuesList.appendChild(li);
    } else if (!filtered.length) {
      const li = document.createElement("li");
      li.className = "issue-item PASS";
      li.textContent = `No ${qaSeverityFilter.toLowerCase()} issues found.`;
      issuesList.appendChild(li);
    } else {
      filtered.forEach((iss) => {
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

    renderIssuesList();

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
    statusBar.textContent = `[${rendererModeLabel()}] Design: ${data.design} | 1um=${data.units} DBU | Macros=${m.macro_count} | Pins=${m.total_pins} | Errors=${data.report.summary.errors} Warnings=${data.report.summary.warnings}`;
  }

  function applyFloorplanData(payload) {
    if (payload.error) {
      setLoading(false);
      showError(payload.error);
      return;
    }
    showError("");
    sceneRequestSeq += 1;
    const reqSeq = sceneRequestSeq;
    data = payload;
    glHasData = false;
    glInstanceCount = 0;
    selectedName = null;
    rulerP1 = null;
    rulerP2 = null;
    visibility.hidden_metals.clear();
    populateUI();
    setBounds(data.full_bounds, 0.06, 0.08);
    if (payload.binary_url && glReady) {
      loadSceneBinary(payload.binary_url, reqSeq, payload.component_count);
    } else {
      setLoading(false);
    }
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
    const jobId = makeJobId();
    statusBar.textContent = "Uploading and analyzing DEF/LEF...";
    setLoading(true, "Uploading DEF/LEF...", 5);
    const stopPolling = startProgressPolling(jobId);
    try {
      const res = await fetch(`/api/analyze?job_id=${encodeURIComponent(jobId)}`, {
        method: "POST",
        headers: authHeaders(),
        body: fd,
      });
      const payload = await res.json();
      if (!res.ok && !payload.error) {
        throw new Error(`Analyze failed (HTTP ${res.status})`);
      }
      applyFloorplanData(payload);
    } catch (err) {
      setLoading(false);
      showError(String(err));
    } finally {
      stopPolling();
    }
  });

  if (guideInput) {
    guideInput.addEventListener("change", async () => {
      if (!guideInput.files || !guideInput.files.length) return;
      const fd = new FormData();
      fd.append("guide_file", guideInput.files[0]);
      statusBar.textContent = "Uploading and parsing route guide...";
      setLoading(true, "Parsing route guide...");
      try {
        const res = await fetch("/api/guide", {
          method: "POST",
          headers: authHeaders(),
          body: fd,
        });
        const payload = await res.json();
        if (!res.ok || payload.error) {
          throw new Error(payload.error || `Guide upload failed (HTTP ${res.status})`);
        }
        guideOverlay = payload;
        visibility.congestion_guide = true;
        showError("");
        render();
        statusBar.textContent = `Route guide loaded: ${payload.net_count || 0} nets, ${payload.rect_count || 0} rects, max congestion=${payload.max_count || 0}`;
      } catch (err) {
        showError(String(err.message || err));
      } finally {
        setLoading(false);
        guideInput.value = "";
      }
    });
  }

  async function loadSample(name) {
    if (!name) return;
    statusBar.textContent = `Loading sample '${name}'...`;
    setLoading(true, `Loading sample '${name}'...`);
    try {
      const res = await fetch(`/api/sample?name=${encodeURIComponent(name)}`);
      const payload = await res.json();
      applyFloorplanData(payload);
    } catch (err) {
      setLoading(false);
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
    const off = document.createElement("canvas");
    off.width = canvas.width;
    off.height = canvas.height;
    const offCtx = off.getContext("2d");
    if (useWebGL()) {
      renderWebGL();
      offCtx.drawImage(glCanvas, 0, 0);
    } else {
      offCtx.fillStyle = "#ffffff";
      offCtx.fillRect(0, 0, off.width, off.height);
    }
    offCtx.drawImage(canvas, 0, 0);

    const a = document.createElement("a");
    a.download = `${(data && data.design) || "floorplan"}_web.png`;
    a.href = off.toDataURL("image/png");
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

  // Touch interactions: 1-finger pan, 2-finger pinch-to-zoom, tap to inspect/ruler
  function touchDistance(t0, t1) {
    return Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY);
  }

  function touchMidpoint(t0, t1, rect) {
    return {
      x: (t0.clientX + t1.clientX) * 0.5 - rect.left,
      y: (t0.clientY + t1.clientY) * 0.5 - rect.top,
    };
  }

  canvas.addEventListener("touchstart", (e) => {
    if (!data) return;
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    if (e.touches.length === 1) {
      const t = e.touches[0];
      touchState = {
        mode: "pan",
        moved: false,
        startX: t.clientX,
        startY: t.clientY,
        startView: { ...view },
        startDist: 0,
        startMidWorld: null,
      };
    } else if (e.touches.length >= 2) {
      const [t0, t1] = [e.touches[0], e.touches[1]];
      const mid = touchMidpoint(t0, t1, rect);
      touchState = {
        mode: "pinch",
        moved: true,
        startX: 0,
        startY: 0,
        startView: { ...view },
        startDist: Math.max(touchDistance(t0, t1), 1),
        startMidWorld: screenToWorld(mid.x, mid.y),
      };
    }
  }, { passive: false });

  canvas.addEventListener("touchmove", (e) => {
    if (!data || touchState.mode === "none") return;
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    if (touchState.mode === "pan" && e.touches.length === 1) {
      const t = e.touches[0];
      const dx = t.clientX - touchState.startX;
      const dy = t.clientY - touchState.startY;
      if (Math.hypot(dx, dy) > 4) touchState.moved = true;
      const dpr = window.devicePixelRatio || 1;
      const scale = getScale();
      const wxShift = (dx * dpr) / scale;
      const wyShift = (dy * dpr) / scale;
      view = {
        x0: touchState.startView.x0 - wxShift,
        x1: touchState.startView.x1 - wxShift,
        y0: touchState.startView.y0 + wyShift,
        y1: touchState.startView.y1 + wyShift,
      };
      render();
    } else if (e.touches.length >= 2) {
      const [t0, t1] = [e.touches[0], e.touches[1]];
      const mid = touchMidpoint(t0, t1, rect);
      const dist = Math.max(touchDistance(t0, t1), 1);
      if (touchState.mode !== "pinch" || !touchState.startMidWorld) {
        touchState = {
          mode: "pinch",
          moved: true,
          startX: 0,
          startY: 0,
          startView: { ...view },
          startDist: dist,
          startMidWorld: screenToWorld(mid.x, mid.y),
        };
        return;
      }
      const zoomFactor = touchState.startDist / dist;
      const sv = touchState.startView;
      const sw = sv.x1 - sv.x0;
      const sh = sv.y1 - sv.y0;
      const dpr = window.devicePixelRatio || 1;
      const newW = sw * zoomFactor;
      const newH = sh * zoomFactor;
      const newScale = Math.min(canvas.width / Math.max(newW, 1), canvas.height / Math.max(newH, 1));
      const anchor = touchState.startMidWorld;
      const cx = anchor.x - (mid.x * dpr - canvas.width * 0.5) / newScale;
      const cy = anchor.y + (mid.y * dpr - canvas.height * 0.5) / newScale;
      view = {
        x0: cx - newW * 0.5,
        x1: cx + newW * 0.5,
        y0: cy - newH * 0.5,
        y1: cy + newH * 0.5,
      };
      render();
    }
  }, { passive: false });

  function handleTouchEnd(e) {
    if (!data) {
      touchState.mode = "none";
      return;
    }
    if (e.touches.length === 1 && touchState.mode === "pinch") {
      // Transition cleanly back to 1-finger pan without jumping
      const t = e.touches[0];
      touchState = {
        mode: "pan",
        moved: true,
        startX: t.clientX,
        startY: t.clientY,
        startView: { ...view },
        startDist: 0,
        startMidWorld: null,
      };
      return;
    }
    if (e.touches.length === 0) {
      const wasTap = touchState.mode === "pan" && !touchState.moved;
      const tapX = touchState.startX;
      const tapY = touchState.startY;
      touchState.mode = "none";
      if (!wasTap) return;
      const rect = canvas.getBoundingClientRect();
      const w = screenToWorld(tapX - rect.left, tapY - rect.top);
      if (rulerMode) {
        const snapped = snapPoint(w.x, w.y);
        if (!rulerP1 || (rulerP1 && rulerP2)) {
          rulerP1 = snapped;
          rulerP2 = null;
          statusBar.textContent = `Ruler start: (${Math.round(snapped[0])}, ${Math.round(snapped[1])}) DBU — tap destination`;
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
    }
  }

  canvas.addEventListener("touchend", handleTouchEnd, { passive: false });
  canvas.addEventListener("touchcancel", handleTouchEnd, { passive: false });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && diffModal && !diffModal.classList.contains("hidden")) {
      closeDiffModal();
      return;
    }
    if (e.key === "Escape" && quickstartModal && !quickstartModal.classList.contains("hidden")) {
      closeQuickstart();
      return;
    }
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
    if (e.key === "r" || e.key === "R") {
      if (data) setBounds(data.full_bounds, 0.06, 0.08);
    } else if (e.key === "Escape") {
      rulerP1 = null;
      rulerP2 = null;
      render();
    }
  });

  // Init: WebGL2 setup, resize canvases, discover samples and auto-load first sample
  async function init() {
    initWebGL2();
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

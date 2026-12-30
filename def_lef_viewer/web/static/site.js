// Shared navigation, scroll-reveal, code-tabs, and interactive Three.js 3D Silicon Die hero

(function initUI() {
  const menuBtn = document.getElementById("menuBtn");
  const navLinks = document.getElementById("navLinks");
  if (menuBtn && navLinks) {
    menuBtn.addEventListener("click", () => navLinks.classList.toggle("open"));
  }

  // Highlight active route in navbar
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  document.querySelectorAll(".nav-links a[data-route]").forEach((link) => {
    if (link.dataset.route === path) link.classList.add("active");
  });

  // Scroll-reveal animation
  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && reveals.length) {
    const obs = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add("in-view");
            obs.unobserve(e.target);
          }
        });
      },
      { threshold: 0.12 }
    );
    reveals.forEach((el) => obs.observe(el));
  } else {
    reveals.forEach((el) => el.classList.add("in-view"));
  }

  // Interactive code switcher + copy button
  const tabs = document.querySelectorAll(".code-tab");
  const blocks = document.querySelectorAll(".code-block");
  const copyBtn = document.getElementById("copyCodeBtn");
  if (tabs.length) {
    tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        tabs.forEach((t) => t.classList.remove("active"));
        blocks.forEach((b) => b.classList.remove("active"));
        tab.classList.add("active");
        const target = document.getElementById(tab.dataset.target);
        if (target) target.classList.add("active");
        if (copyBtn) copyBtn.textContent = "Copy";
      });
    });
  }
  if (copyBtn) {
    copyBtn.addEventListener("click", async () => {
      const active = document.querySelector(".code-block.active code");
      if (!active) return;
      try {
        await navigator.clipboard.writeText(active.innerText);
        copyBtn.textContent = "Copied!";
        setTimeout(() => (copyBtn.textContent = "Copy"), 1500);
      } catch {
        copyBtn.textContent = "Select & Copy";
      }
    });
  }
})();

// Fallback isometric 2D silicon die animation if Three.js CDN is unreachable
function startFallback2D(canvas) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  let t = 0;
  function resize() {
    const r = canvas.parentElement.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, r.width * dpr);
    canvas.height = Math.max(1, r.height * dpr);
  }
  resize();
  window.addEventListener("resize", resize);
  function draw() {
    t += 0.015;
    const w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    const cx = w * 0.5, cy = h * 0.52;
    const s = Math.min(w, h) * 0.34;
    const iso = (x, y, z) => [cx + (x - y) * s * 0.86, cy + (x + y) * s * 0.42 - z * s * 0.55 + Math.sin(t) * 6];
    const quad = (z, size, fill, stroke) => {
      const pts = [iso(-size, -size, z), iso(size, -size, z), iso(size, size, z), iso(-size, size, z)];
      ctx.beginPath();
      pts.forEach(([px, py], i) => (i ? ctx.lineTo(px, py) : ctx.moveTo(px, py)));
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 1.5;
      ctx.stroke();
    };
    quad(-0.18, 0.92, "rgba(15,23,42,0.92)", "#38bdf8");
    quad(0.0, 0.86, "rgba(34,197,94,0.16)", "rgba(34,197,94,0.7)");
    quad(0.24 + Math.sin(t) * 0.03, 0.72, "rgba(56,189,248,0.14)", "rgba(56,189,248,0.75)");
    quad(0.46 + Math.sin(t + 1) * 0.03, 0.62, "rgba(245,158,11,0.12)", "rgba(245,158,11,0.75)");
    requestAnimationFrame(draw);
  }
  draw();
}

// Interactive Three.js 3D Silicon Die & Multi-Layer Metal Stack
const heroCanvas = document.getElementById("hero3dCanvas");
if (heroCanvas) {
  (async () => {
    try {
      let THREE;
      try {
        THREE = await import("/vendor/three.module.js");
      } catch {
        THREE = await import("https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js");
      }
      const wrap = heroCanvas.parentElement;
      const renderer = new THREE.WebGLRenderer({ canvas: heroCanvas, antialias: true, alpha: true });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

      const scene = new THREE.Scene();
      const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
      camera.position.set(0, 4.4, 7.6);
      camera.lookAt(0, 0.25, 0);

      // Lights
      scene.add(new THREE.AmbientLight(0x8ec5ff, 0.75));
      const key = new THREE.DirectionalLight(0x38bdf8, 1.4);
      key.position.set(6, 10, 6);
      scene.add(key);
      const rim = new THREE.DirectionalLight(0x22c55e, 1.1);
      rim.position.set(-6, 5, -5);
      scene.add(rim);

      const dieGroup = new THREE.Group();
      scene.add(dieGroup);

      // Substrate wafer base
      const baseGeo = new THREE.BoxGeometry(5.6, 0.22, 5.6);
      const baseMat = new THREE.MeshStandardMaterial({ color: 0x0f172a, metalness: 0.65, roughness: 0.35 });
      const base = new THREE.Mesh(baseGeo, baseMat);
      base.position.y = -0.15;
      dieGroup.add(base);

      // Die outline glow frame
      const edges = new THREE.EdgesGeometry(new THREE.BoxGeometry(5.64, 0.24, 5.64));
      dieGroup.add(new THREE.LineSegments(edges, new THREE.LineBasicMaterial({ color: 0x38bdf8 })));

      // Standard-cell core sea (green glowing grid)
      const corePlane = new THREE.Mesh(
        new THREE.BoxGeometry(3.4, 0.08, 3.4),
        new THREE.MeshStandardMaterial({ color: 0x16a34a, emissive: 0x064e3b, emissiveIntensity: 0.7, roughness: 0.45 })
      );
      corePlane.position.y = 0.02;
      dieGroup.add(corePlane);

      // SRAM Macro blocks arranged around perimeter (mirroring ISPD19 style)
      const macroMat = new THREE.MeshStandardMaterial({
        color: 0x1d4ed8,
        emissive: 0x0c4a6e,
        emissiveIntensity: 0.5,
        metalness: 0.5,
        roughness: 0.3,
      });
      const macroEdgeMat = new THREE.LineBasicMaterial({ color: 0x7dd3fc });
      const positions = [];
      for (let i = -2; i <= 2; i++) {
        positions.push([i * 0.96, -2.18, 0.78, 0.56]);
        positions.push([i * 0.96, 2.18, 0.78, 0.56]);
      }
      positions.push([-2.22, -0.75, 0.58, 1.0]);
      positions.push([-2.22, 0.75, 0.58, 1.0]);
      positions.push([2.22, -0.75, 0.58, 1.0]);
      positions.push([2.22, 0.75, 0.58, 1.0]);

      positions.forEach(([x, z, w, d], idx) => {
        const h = idx % 3 === 0 ? 0.42 : 0.32;
        const g = new THREE.BoxGeometry(w, h, d);
        const m = new THREE.Mesh(g, macroMat);
        m.position.set(x, h * 0.5 - 0.02, z);
        dieGroup.add(m);
        const eg = new THREE.LineSegments(new THREE.EdgesGeometry(g), macroEdgeMat);
        eg.position.copy(m.position);
        dieGroup.add(eg);
      });

      // Elevated Metal Routing Layers (M4 vertical + M5 horizontal + M8 PDN)
      const metalGroup = new THREE.Group();
      dieGroup.add(metalGroup);
      const layerSpecs = [
        { y: 0.85, color: 0x38bdf8, dir: "x", count: 9 },
        { y: 1.25, color: 0xf59e0b, dir: "z", count: 9 },
        { y: 1.68, color: 0xa855f7, dir: "x", count: 5 },
      ];
      layerSpecs.forEach(({ y, color, dir, count }) => {
        const mat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.65 });
        const span = 4.9;
        for (let i = 0; i < count; i++) {
          const offset = -span * 0.5 + (i / (count - 1)) * span;
          const barGeo = dir === "x"
            ? new THREE.BoxGeometry(span, 0.025, 0.045)
            : new THREE.BoxGeometry(0.045, 0.025, span);
          const bar = new THREE.Mesh(barGeo, mat);
          bar.position.set(dir === "z" ? offset : 0, y, dir === "x" ? offset : 0);
          metalGroup.add(bar);
        }
      });

      // Subtle floating I/O pin particles
      const pCount = 80;
      const pPos = new Float32Array(pCount * 3);
      for (let i = 0; i < pCount; i++) {
        pPos[i * 3] = (Math.random() - 0.5) * 8;
        pPos[i * 3 + 1] = Math.random() * 2.8 - 0.2;
        pPos[i * 3 + 2] = (Math.random() - 0.5) * 8;
      }
      const pGeo = new THREE.BufferGeometry();
      pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
      const particles = new THREE.Points(
        pGeo,
        new THREE.PointsMaterial({ color: 0x7dd3fc, size: 0.055, transparent: true, opacity: 0.6 })
      );
      scene.add(particles);

      let targetRx = 0.05, targetRy = 0.0;
      wrap.addEventListener("mousemove", (e) => {
        const r = wrap.getBoundingClientRect();
        const nx = (e.clientX - r.left) / r.width - 0.5;
        const ny = (e.clientY - r.top) / r.height - 0.5;
        targetRy = nx * 0.85;
        targetRx = ny * 0.35;
      });

      function onResize() {
        const r = wrap.getBoundingClientRect();
        const w = Math.max(1, r.width);
        const h = Math.max(1, r.height);
        renderer.setSize(w, h, false);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
      }
      onResize();
      window.addEventListener("resize", onResize);

      let t = 0;
      function animate() {
        requestAnimationFrame(animate);
        t += 0.008;
        dieGroup.rotation.y += (t * 0.35 + targetRy - dieGroup.rotation.y) * 0.05;
        dieGroup.rotation.x += (targetRx - dieGroup.rotation.x) * 0.05;
        metalGroup.position.y = Math.sin(t * 2.1) * 0.09;
        particles.rotation.y = -t * 0.1;
        renderer.render(scene, camera);
      }
      animate();
    } catch {
      startFallback2D(heroCanvas);
    }
  })();
}

/* =========================================================================
   REACT BITS — SAFETY SHIELD ADAPTATION (Vanilla JS)
   Zero-dependency implementation of:
     - SpotlightCard (cursor & focus luminance)
     - Chronology Stepper (with glider + ARIA tablist keyboard nav)
     - CountUp (tabular numeral interpolation)
     - ClickSpark (calm emerald confirmation sparks)
     - Magnet (restrained tactile lift for secondary non-SOS controls)
   ========================================================================= */

(function () {
  const REDUCED_MOTION = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---- 1. SpotlightCard ---- */
  function initSpotlightCards() {
    if (REDUCED_MOTION()) return;
    document.querySelectorAll("[data-rb-spotlight]").forEach((card) => {
      if (card.__rbSpotBound) return;
      card.__rbSpotBound = true;
      card.addEventListener("pointermove", (e) => {
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--rb-sx", `${e.clientX - rect.left}px`);
        card.style.setProperty("--rb-sy", `${e.clientY - rect.top}px`);
      });
    });
  }

  /* ---- 2. Human Chronology Stepper ---- */
  function initChronologySteppers() {
    document.querySelectorAll("[data-rb-stepper]").forEach((stepper) => {
      if (stepper.__rbStepBound) return;
      stepper.__rbStepBound = true;

      const tabs = Array.from(stepper.querySelectorAll('[role="tab"]'));
      const panels = Array.from(stepper.querySelectorAll('[role="tabpanel"]'));
      const glider = stepper.querySelector(".rb-stepper-glider");
      const track = stepper.querySelector(".rb-stepper-track");

      function positionGlider(activeTab) {
        if (!glider || !track || !activeTab) return;
        if (window.innerWidth <= 900) {
          glider.style.width = "0px";
          return;
        }
        const tRect = track.getBoundingClientRect();
        const aRect = activeTab.getBoundingClientRect();
        const padLeft = 5.6;
        glider.style.width = `${aRect.width}px`;
        glider.style.transform = `translateX(${aRect.left - tRect.left - padLeft}px)`;
      }

      function activate(index, moveFocus = false) {
        tabs.forEach((t, i) => {
          const selected = i === index;
          t.setAttribute("aria-selected", selected ? "true" : "false");
          t.tabIndex = selected ? 0 : -1;
        });
        panels.forEach((p, i) => {
          if (i === index) {
            p.hidden = false;
          } else {
            p.hidden = true;
          }
        });
        positionGlider(tabs[index]);
        if (moveFocus && tabs[index]) tabs[index].focus();
      }

      tabs.forEach((tab, idx) => {
        tab.addEventListener("click", () => activate(idx, false));
        tab.addEventListener("keydown", (e) => {
          let next = null;
          if (e.key === "ArrowRight") next = (idx + 1) % tabs.length;
          else if (e.key === "ArrowLeft") next = (idx - 1 + tabs.length) % tabs.length;
          else if (e.key === "Home") next = 0;
          else if (e.key === "End") next = tabs.length - 1;
          if (next !== null) {
            e.preventDefault();
            activate(next, true);
          }
        });
      });

      const currentIdx = Math.max(
        0,
        tabs.findIndex((t) => t.getAttribute("aria-selected") === "true")
      );
      activate(currentIdx, false);
      window.addEventListener("resize", () => {
        const idx = Math.max(
          0,
          tabs.findIndex((t) => t.getAttribute("aria-selected") === "true")
        );
        positionGlider(tabs[idx]);
      });

      stepper.__activatePhase = activate;
    });
  }

  /* ---- 3. CountUp Tabular Numerals ---- */
  function initCountUps() {
    const els = document.querySelectorAll("[data-rb-countup]");
    if (!els.length) return;

    els.forEach((el) => {
      if (el.__rbCounted) return;
      el.__rbCounted = true;
      const target = parseFloat(el.getAttribute("data-rb-countup"));
      const suffix = el.getAttribute("data-rb-suffix") || "";
      if (Number.isNaN(target)) return;

      if (REDUCED_MOTION() || target === 0) {
        el.textContent = `${Math.round(target)}${suffix}`;
        return;
      }

      const start = performance.now();
      const duration = 560;
      function step(now) {
        const p = Math.min(1, (now - start) / duration);
        const eased = 1 - Math.pow(1 - p, 3);
        const val = Math.round(target * eased);
        el.textContent = `${val}${suffix}`;
        if (p < 1) requestAnimationFrame(step);
      }
      requestAnimationFrame(step);
    });
  }

  /* ---- 4. Calm ClickSpark (Emerald Positive Reassurance Only) ---- */
  let sparkCanvas = null;
  let sparkCtx = null;
  let sparks = [];
  let sparkRaf = null;

  function ensureSparkCanvas() {
    if (sparkCanvas) return;
    sparkCanvas = document.createElement("canvas");
    sparkCanvas.className = "rb-spark-canvas";
    sparkCanvas.setAttribute("aria-hidden", "true");
    document.body.appendChild(sparkCanvas);
    sparkCtx = sparkCanvas.getContext("2d");
    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      sparkCanvas.width = window.innerWidth * dpr;
      sparkCanvas.height = window.innerHeight * dpr;
      if (sparkCtx) sparkCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);
  }

  function triggerClickSpark(targetEl, color = "#1b7e53") {
    if (REDUCED_MOTION() || !targetEl) return;
    ensureSparkCanvas();
    const rect = targetEl.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    const now = performance.now();
    const count = 8;
    for (let i = 0; i < count; i++) {
      sparks.push({
        x,
        y,
        angle: (2 * Math.PI * i) / count,
        start: now,
        color,
      });
    }
    if (!sparkRaf) sparkRaf = requestAnimationFrame(drawSparks);
  }

  function drawSparks(now) {
    if (!sparkCtx || !sparkCanvas) return;
    sparkCtx.clearRect(0, 0, window.innerWidth, window.innerHeight);
    const duration = 360;
    const maxRadius = 24;
    sparks = sparks.filter((s) => {
      const elapsed = now - s.start;
      if (elapsed >= duration) return false;
      const t = elapsed / duration;
      const ease = 1 - Math.pow(1 - t, 3);
      const dist = ease * maxRadius;
      const len = 8 * (1 - ease);
      const x1 = s.x + dist * Math.cos(s.angle);
      const y1 = s.y + dist * Math.sin(s.angle);
      const x2 = s.x + (dist + len) * Math.cos(s.angle);
      const y2 = s.y + (dist + len) * Math.sin(s.angle);
      sparkCtx.strokeStyle = s.color;
      sparkCtx.lineWidth = 2;
      sparkCtx.lineCap = "round";
      sparkCtx.beginPath();
      sparkCtx.moveTo(x1, y1);
      sparkCtx.lineTo(x2, y2);
      sparkCtx.stroke();
      return true;
    });
    if (sparks.length) {
      sparkRaf = requestAnimationFrame(drawSparks);
    } else {
      sparkRaf = null;
    }
  }

  /* ---- 5. Restrained Magnet (Only Desktop Non-SOS Secondary Pills) ---- */
  function initMagnetPills() {
    if (REDUCED_MOTION() || (window.matchMedia && !window.matchMedia("(pointer: fine)").matches)) return;
    document.querySelectorAll("[data-rb-magnet]").forEach((el) => {
      if (el.__rbMagBound) return;
      el.__rbMagBound = true;
      el.addEventListener("pointermove", (e) => {
        const rect = el.getBoundingClientRect();
        const dx = ((e.clientX - (rect.left + rect.width / 2)) / (rect.width / 2)) * 3.5;
        const dy = ((e.clientY - (rect.top + rect.height / 2)) / (rect.height / 2)) * 2.5;
        el.style.transform = `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0)`;
      });
      el.addEventListener("pointerleave", () => {
        el.style.transform = "";
      });
    });
  }

  function initAll() {
    initSpotlightCards();
    initChronologySteppers();
    initCountUps();
    initMagnetPills();
  }

  window.SafetyReactBits = {
    init: initAll,
    spark: triggerClickSpark,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAll);
  } else {
    initAll();
  }
})();

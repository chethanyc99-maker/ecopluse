import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

function prefersReducedMotion() {
  return (
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Clones live DOM subtree for inert visual mirroring (re-syncs canvases & strips duplicate IDs/focus).
 */
function buildSanitizedMirrorClone(sourceNode) {
  const clone = sourceNode.cloneNode(true);
  const idNodes = clone.querySelectorAll(
    "[id]:not(linearGradient):not(radialGradient):not(clipPath):not(mask):not(filter):not(pattern)"
  );
  idNodes.forEach((node) => node.removeAttribute("id"));
  clone.querySelectorAll("[tabindex]").forEach((node) => node.removeAttribute("tabindex"));

  // Preserve canvas pixels (if any custom canvases exist) and sync <select> display state
  const srcCanvases = sourceNode.querySelectorAll("canvas");
  const dstCanvases = clone.querySelectorAll("canvas");
  srcCanvases.forEach((sc, idx) => {
    const dc = dstCanvases[idx];
    if (!dc || sc.width === 0 || sc.height === 0) return;
    dc.width = sc.width;
    dc.height = sc.height;
    try {
      const ctx = dc.getContext("2d");
      if (ctx) ctx.drawImage(sc, 0, 0);
    } catch {
      // Cross-origin tainted canvases are skipped safely
    }
  });

  return clone;
}

function renderTabGlyph(tab, isFilled, className = "h-5 w-5") {
  if (isFilled && tab.filledIcon) {
    const FilledIcon = tab.filledIcon;
    return <FilledIcon className={className} />;
  }
  const OutlineIcon = tab.icon;
  if (!OutlineIcon) return null;
  if (isFilled) {
    return (
      <OutlineIcon
        className={className}
        strokeWidth={2.2}
        fill="currentColor"
        fillOpacity={0.26}
      />
    );
  }
  return <OutlineIcon className={className} strokeWidth={1.75} fill="none" />;
}

const DEFAULT_PLACEHOLDER_TABS = [
  { id: "updates", label: "Updates" },
  { id: "calls", label: "Calls" },
  { id: "communities", label: "Communities" },
  { id: "chats", label: "Chats" },
  { id: "you", label: "You" },
];

/**
 * Interactive Apple iOS 26-style Floating "Liquid Glass" Pill Tab Bar.
 *
 * Optics & Physics:
 * - Centered floating capsule (~76px high) over scrollable page typography.
 * - Lighter edge-refraction filter (`#liquid-glass-bar-refract`) on the resting bar backdrop.
 * - Lifted Liquid Glass lens bubble (~108px high, ~1.45x slot width) containing a synced
 *   1.35x-magnified mirror of both the underlying scrollable page content and filled-icon tab track,
 *   fed through 3-channel RGB prismatic dispersion (`#liquid-glass-lens-refract`).
 * - Smooth damped spring + rubber-band edge overscroll + velocity-coupled jelly squash-and-stretch.
 */
export default function LiquidGlassTabBar({
  tabs = DEFAULT_PLACEHOLDER_TABS,
  activeId,
  onSelect,
  scrollContainerRef,
  mirrorSourceRef,
  mirrorKey = "",
  ariaLabel = "Primary navigation",
  className = "",
}) {
  const safeTabs = tabs.length > 0 ? tabs : DEFAULT_PLACEHOLDER_TABS;
  const activeIndex = safeTabs.findIndex((t) => t.id === activeId);
  const hasActiveTab = activeIndex >= 0;

  const barRef = useRef(null);
  const restingPillRef = useRef(null);
  const lensRef = useRef(null);
  const lensZoomRef = useRef(null);
  const lensWorldRef = useRef(null);
  const barBgMirrorRef = useRef(null);
  const lensBgMirrorRef = useRef(null);
  const barMirrorHostRef = useRef(null);
  const lensMirrorHostRef = useRef(null);
  const scrollSpecularRef = useRef(null);
  const tabButtonRefs = useRef([]);

  const liftTimerRef = useRef(null);
  const scrollInertiaRef = useRef({
    y: 0,
    vy: 0,
    sheen: 0,
    lastScrollTop: 0,
    rafId: null,
    lastTs: 0,
  });
  const [lifted, setLifted] = useState(false);
  const [hoveredIdx, setHoveredIdx] = useState(hasActiveTab ? activeIndex : 0);
  const [barSize, setBarSize] = useState({ width: 368, height: 56 });

  const geomRef = useRef({
    barW: 368,
    barH: 56,
    padX: 4,
    slotW: 72,
    minCx: 40,
    maxCx: 328,
  });

  const springRef = useRef({
    cx: 0,
    vcx: 0,
    targetCx: 0,
    w: 68,
    vw: 0,
    targetW: 68,
    h: 48,
    vh: 0,
    targetH: 48,
    mag: 1.0,
    vmag: 0,
    targetMag: 1.0,
    alpha: 0,
    valpha: 0,
    targetAlpha: 0,
    initialized: false,
    rafId: null,
    lastTs: 0,
  });

  const dragRef = useRef({
    active: false,
    pointerId: null,
    startClientX: 0,
    startCx: 0,
    moved: false,
  });

  const slotCenterX = useCallback((idx) => {
    const g = geomRef.current;
    const clampedIdx = Math.max(0, Math.min(safeTabs.length - 1, idx));
    return g.padX + (clampedIdx + 0.5) * g.slotW;
  }, [safeTabs.length]);

  const measureGeometry = useCallback(() => {
    const bar = barRef.current;
    if (!bar) return;
    const rect = bar.getBoundingClientRect();
    if (rect.width <= 0) return;

    const padX = 4;
    const barW = rect.width;
    const barH = rect.height || 56;
    const slotW = (barW - padX * 2) / Math.max(1, safeTabs.length);
    const minCx = padX + slotW * 0.5;
    const maxCx = padX + (safeTabs.length - 0.5) * slotW;

    geomRef.current = { barW, barH, padX, slotW, minCx, maxCx };
    setBarSize((prev) =>
      Math.abs(prev.width - barW) < 0.5 && Math.abs(prev.height - barH) < 0.5
        ? prev
        : { width: barW, height: barH }
    );
  }, [safeTabs.length]);

  const updateMirrorTransforms = useCallback(() => {
    const bar = barRef.current;
    const src = mirrorSourceRef?.current;
    if (!bar || !src) return;

    const barRect = bar.getBoundingClientRect();
    const srcRect = src.getBoundingClientRect();
    const dx = srcRect.left - barRect.left;
    const dy = srcRect.top - barRect.top;
    const srcW = srcRect.width;

    if (barBgMirrorRef.current) {
      barBgMirrorRef.current.style.width = `${srcW}px`;
      barBgMirrorRef.current.style.transform = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(
        2
      )}px, 0px)`;
    }
    if (lensBgMirrorRef.current) {
      lensBgMirrorRef.current.style.width = `${srcW}px`;
      lensBgMirrorRef.current.style.transform = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(
        2
      )}px, 0px)`;
    }
  }, [mirrorSourceRef]);

  // Keep lightweight inert DOM mirrors synchronized with page mutations (throttled outside scroll)
  useEffect(() => {
    const src = mirrorSourceRef?.current;
    if (!src) return undefined;

    let rafLock = null;
    let debounceTimer = null;

    const rebuildSnapshot = () => {
      try {
        if (barMirrorHostRef.current) {
          barMirrorHostRef.current.replaceChildren(buildSanitizedMirrorClone(src));
        }
        if (lensMirrorHostRef.current) {
          lensMirrorHostRef.current.replaceChildren(buildSanitizedMirrorClone(src));
        }
        updateMirrorTransforms();
      } catch {
        // Ignore transient detached DOM mutations during navigation transitions
      }
    };

    const scheduleRebuild = () => {
      if (debounceTimer) clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        if (rafLock) cancelAnimationFrame(rafLock);
        rafLock = requestAnimationFrame(rebuildSnapshot);
      }, 140);
    };

    // Immediate initial clone on route/data key changes
    rafLock = requestAnimationFrame(rebuildSnapshot);

    const observer =
      typeof MutationObserver !== "undefined"
        ? new MutationObserver(scheduleRebuild)
        : null;
    if (observer) {
      observer.observe(src, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: ["class", "style", "d", "transform"],
      });
    }

    return () => {
      if (observer) observer.disconnect();
      if (debounceTimer) clearTimeout(debounceTimer);
      if (rafLock) cancelAnimationFrame(rafLock);
    };
  }, [mirrorSourceRef, mirrorKey, updateMirrorTransforms]);

  // Keep mirror pixel-aligned to container scrollTop + gentle vertical scroll-velocity inertia
  useEffect(() => {
    const scroller = scrollContainerRef?.current || window;
    const s = scrollInertiaRef.current;
    s.lastScrollTop =
      scroller === window ? window.scrollY || 0 : scroller.scrollTop || 0;

    const tickScrollInertia = (now) => {
      const dt = Math.min(0.032, Math.max(0.004, (now - s.lastTs) / 1000));
      s.lastTs = now;

      const stiffness = 215;
      const damping = 14.5;
      const ay = stiffness * (0 - s.y) - damping * s.vy;
      s.vy += ay * dt;
      s.y = Math.max(-3.5, Math.min(3.5, s.y + s.vy * dt));
      s.sheen = Math.min(1, Math.hypot(s.vy * 0.025, s.y * 0.28));

      const scaleY = 1 + Math.min(0.032, Math.abs(s.vy) * 0.00055);
      if (barRef.current) {
        barRef.current.style.transform = `translate3d(0px, ${s.y.toFixed(
          2
        )}px, 0px) scaleY(${scaleY.toFixed(4)})`;
      }
      if (scrollSpecularRef.current) {
        scrollSpecularRef.current.style.opacity = `${(0.22 + s.sheen * 0.58).toFixed(3)}`;
      }
      updateMirrorTransforms();

      if (Math.abs(s.y) < 0.04 && Math.abs(s.vy) < 0.35) {
        s.y = 0;
        s.vy = 0;
        s.sheen = 0;
        if (barRef.current) {
          barRef.current.style.transform = "translate3d(0px, 0px, 0px) scaleY(1)";
        }
        if (scrollSpecularRef.current) {
          scrollSpecularRef.current.style.opacity = "0.22";
        }
        s.rafId = null;
      } else {
        s.rafId = requestAnimationFrame(tickScrollInertia);
      }
    };

    const onScroll = () => {
      updateMirrorTransforms();

      const curTop =
        scroller === window ? window.scrollY || 0 : scroller.scrollTop || 0;
      const rawDelta = curTop - s.lastScrollTop;
      s.lastScrollTop = curTop;

      if (prefersReducedMotion()) {
        s.y = 0;
        s.vy = 0;
        if (barRef.current) barRef.current.style.transform = "";
        return;
      }

      const delta =
        Math.abs(rawDelta) > 120 ? Math.sign(rawDelta) * 40 : rawDelta;
      s.vy = Math.max(-52, Math.min(52, s.vy - delta * 0.85));
      if (!s.rafId) {
        s.lastTs = performance.now();
        s.rafId = requestAnimationFrame(tickScrollInertia);
      }
    };

    const onResize = () => {
      measureGeometry();
      updateMirrorTransforms();
    };

    scroller.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onResize, { passive: true });

    let ro = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(onResize);
      if (barRef.current) ro.observe(barRef.current);
      if (mirrorSourceRef?.current) ro.observe(mirrorSourceRef.current);
    }

    onResize();

    return () => {
      scroller.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
      if (ro) ro.disconnect();
      if (s.rafId) {
        cancelAnimationFrame(s.rafId);
        s.rafId = null;
      }
    };
  }, [scrollContainerRef, mirrorSourceRef, measureGeometry, updateMirrorTransforms]);

  const applyLensFrame = useCallback(
    (st, reduced) => {
      const g = geomRef.current;
      const lens = lensRef.current;
      const zoom = lensZoomRef.current;
      const world = lensWorldRef.current;
      const resting = restingPillRef.current;

      const lensLeft = st.cx - st.w / 2;
      const lensTop = g.barH / 2 - st.h / 2;

      // Velocity-driven liquid jelly squash-and-stretch
      const speed = Math.abs(st.vcx);
      const stretch = reduced ? 0 : Math.min(0.14, speed * 0.00018);
      const sx = 1 + stretch;
      const sy = Math.max(0.88, 1 - stretch * 0.45);

      if (lens) {
        lens.style.width = `${st.w.toFixed(2)}px`;
        lens.style.height = `${st.h.toFixed(2)}px`;
        lens.style.opacity = `${Math.max(0, Math.min(1, st.alpha)).toFixed(3)}`;
        lens.style.transform = `translate3d(${lensLeft.toFixed(2)}px, ${lensTop.toFixed(
          2
        )}px, 0px) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
      }

      if (zoom) {
        zoom.style.transform = `scale(${(reduced ? 1 : st.mag).toFixed(4)})`;
      }

      if (world) {
        world.style.transform = `translate3d(${(-lensLeft).toFixed(2)}px, ${(-lensTop).toFixed(
          2
        )}px, 0px)`;
      }

      if (resting) {
        const restW = Math.max(44, g.slotW - 4);
        const restLeft = st.cx - restW / 2;
        const restOpacity = hasActiveTab ? Math.max(0, 1 - st.alpha * 1.15) : 0;
        resting.style.width = `${restW.toFixed(2)}px`;
        resting.style.opacity = `${restOpacity.toFixed(3)}`;
        resting.style.transform = `translate3d(${restLeft.toFixed(2)}px, 0px, 0px)`;
      }
    },
    [hasActiveTab]
  );

  const startSpring = useCallback(() => {
    const st = springRef.current;
    if (st.rafId) return;

    const reduced = prefersReducedMotion();
    if (reduced || !st.initialized) {
      st.cx = st.targetCx;
      st.w = st.targetW;
      st.h = st.targetH;
      st.mag = st.targetMag;
      st.alpha = st.targetAlpha;
      st.vcx = 0;
      st.vw = 0;
      st.vh = 0;
      st.vmag = 0;
      st.valpha = 0;
      st.initialized = true;
      applyLensFrame(st, reduced);
      return;
    }

    st.lastTs = performance.now();

    const tick = (now) => {
      const dt = Math.min(0.032, Math.max(0.004, (now - st.lastTs) / 1000));
      st.lastTs = now;
      updateMirrorTransforms();

      // Tuned liquid spring constants (snappy x-track, elastic overshoot on bubble size & lens)
      const kPos = dragRef.current.active ? 540 : 310;
      const dPos = dragRef.current.active ? 28 : 19;

      const kSize = 275;
      const dSize = 16;

      const stepVar = (val, vel, target, k, d) => {
        const a = k * (target - val) - d * vel;
        const nextVel = vel + a * dt;
        const nextVal = val + nextVel * dt;
        return [nextVal, nextVel];
      };

      [st.cx, st.vcx] = stepVar(st.cx, st.vcx, st.targetCx, kPos, dPos);
      [st.w, st.vw] = stepVar(st.w, st.vw, st.targetW, kSize, dSize);
      [st.h, st.vh] = stepVar(st.h, st.vh, st.targetH, kSize, dSize);
      [st.mag, st.vmag] = stepVar(st.mag, st.vmag, st.targetMag, kSize, dSize);
      [st.alpha, st.valpha] = stepVar(st.alpha, st.valpha, st.targetAlpha, 340, 24);

      applyLensFrame(st, false);

      const settled =
        !dragRef.current.active &&
        Math.abs(st.targetCx - st.cx) < 0.15 &&
        Math.abs(st.targetW - st.w) < 0.2 &&
        Math.abs(st.targetH - st.h) < 0.2 &&
        Math.abs(st.targetAlpha - st.alpha) < 0.01 &&
        Math.abs(st.vcx) < 1.5 &&
        Math.abs(st.vw) < 1.5 &&
        Math.abs(st.vh) < 1.5;

      if (settled) {
        st.cx = st.targetCx;
        st.w = st.targetW;
        st.h = st.targetH;
        st.mag = st.targetMag;
        st.alpha = st.targetAlpha;
        st.vcx = 0;
        st.vw = 0;
        st.vh = 0;
        st.vmag = 0;
        st.valpha = 0;
        applyLensFrame(st, false);
        st.rafId = null;
      } else {
        st.rafId = requestAnimationFrame(tick);
      }
    };

    st.rafId = requestAnimationFrame(tick);
  }, [applyLensFrame, updateMirrorTransforms]);

  useLayoutEffect(() => {
    measureGeometry();
    if (dragRef.current.active) return;

    const g = geomRef.current;
    const st = springRef.current;

    const targetIdx = hasActiveTab ? activeIndex : hoveredIdx;
    const cx = slotCenterX(targetIdx);
    const restW = Math.max(44, g.slotW - 4);
    const liftedW = Math.min(g.slotW * 1.4, Math.max(restW + 18, g.slotW * 1.4));

    st.targetCx = cx;
    if (lifted) {
      st.targetW = liftedW;
      st.targetH = 80;
      st.targetMag = 1.35;
      st.targetAlpha = 1;
    } else {
      st.targetW = restW;
      st.targetH = 48;
      st.targetMag = 1.0;
      st.targetAlpha = 0;
    }

    startSpring();
  }, [activeIndex, hasActiveTab, hoveredIdx, lifted, slotCenterX, startSpring, measureGeometry]);

  useEffect(() => {
    return () => {
      if (liftTimerRef.current) clearTimeout(liftTimerRef.current);
      if (springRef.current.rafId) cancelAnimationFrame(springRef.current.rafId);
    };
  }, []);

  const triggerTemporaryLift = useCallback((duration = 280) => {
    if (prefersReducedMotion()) return;
    if (liftTimerRef.current) clearTimeout(liftTimerRef.current);
    setLifted(true);
    liftTimerRef.current = setTimeout(() => {
      setLifted(false);
    }, duration);
  }, []);

  const indexForLocalX = useCallback(
    (localX) => {
      const g = geomRef.current;
      const idx = Math.floor((localX - g.padX) / Math.max(1, g.slotW));
      return Math.max(0, Math.min(safeTabs.length - 1, idx));
    },
    [safeTabs.length]
  );

  const rubberBandCenter = useCallback((rawCx) => {
    const { minCx, maxCx } = geomRef.current;
    if (rawCx < minCx) {
      const over = rawCx - minCx;
      return minCx + (over * 0.28) / (1 + Math.abs(over) / 140);
    }
    if (rawCx > maxCx) {
      const over = rawCx - maxCx;
      return maxCx + (over * 0.28) / (1 + Math.abs(over) / 140);
    }
    return rawCx;
  }, []);

  const handlePointerDown = (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    const bar = barRef.current;
    if (!bar) return;

    if (liftTimerRef.current) {
      clearTimeout(liftTimerRef.current);
      liftTimerRef.current = null;
    }

    const rect = bar.getBoundingClientRect();
    const localX = e.clientX - rect.left;
    const pickedIdx = indexForLocalX(localX);
    const startCx = slotCenterX(pickedIdx);

    dragRef.current = {
      active: true,
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startCx,
      moved: false,
    };

    try {
      bar.setPointerCapture(e.pointerId);
    } catch {
      // Ignore synthetic events
    }

    setHoveredIdx(pickedIdx);
    setLifted(true);

    // Move target toward pressed slot so dragging tracks directly under pointer
    const g = geomRef.current;
    const liftedW = Math.min(g.slotW * 1.4, Math.max(g.slotW + 14, g.slotW * 1.4));
    const st = springRef.current;
    st.targetCx = startCx;
    st.targetW = liftedW;
    st.targetH = 80;
    st.targetMag = 1.35;
    st.targetAlpha = 1;
    startSpring();
  };

  const handlePointerMove = (e) => {
    if (!dragRef.current.active) return;
    const deltaX = e.clientX - dragRef.current.startClientX;
    if (Math.abs(deltaX) > 4) {
      dragRef.current.moved = true;
    }
    const clampedCx = rubberBandCenter(dragRef.current.startCx + deltaX);
    springRef.current.targetCx = clampedCx;
    setHoveredIdx(indexForLocalX(clampedCx));
    startSpring();
  };

  const finishPointerDrag = (e, cancelled = false) => {
    if (!dragRef.current.active) return;
    const bar = barRef.current;
    const didMove = dragRef.current.moved;
    dragRef.current.active = false;

    try {
      if (bar && bar.hasPointerCapture(e.pointerId)) {
        bar.releasePointerCapture(e.pointerId);
      }
    } catch {
      // Ignore
    }

    const rect = bar ? bar.getBoundingClientRect() : null;
    let targetIdx = hasActiveTab ? activeIndex : 0;

    if (!cancelled) {
      if (didMove) {
        targetIdx = indexForLocalX(springRef.current.cx);
      } else if (rect) {
        targetIdx = indexForLocalX(e.clientX - rect.left);
      }
      const nextTab = safeTabs[targetIdx];
      if (nextTab && onSelect) {
        onSelect(nextTab.id);
      }
      setHoveredIdx(targetIdx);

      // On tap-transition across tabs, keep lens lifted cleanly as it slides then deflates
      if (!didMove && targetIdx !== activeIndex) {
        springRef.current.targetCx = slotCenterX(targetIdx);
        startSpring();
        triggerTemporaryLift(240);
        return;
      }
    }

    setLifted(false);
  };

  const handleKeyDown = (e) => {
    const cur = hasActiveTab ? activeIndex : 0;
    let nextIdx = null;
    if (e.key === "ArrowRight") {
      nextIdx = (cur + 1) % safeTabs.length;
    } else if (e.key === "ArrowLeft") {
      nextIdx = (cur - 1 + safeTabs.length) % safeTabs.length;
    } else if (e.key === "Home") {
      nextIdx = 0;
    } else if (e.key === "End") {
      nextIdx = safeTabs.length - 1;
    }
    if (nextIdx === null) return;
    e.preventDefault();
    const target = safeTabs[nextIdx];
    setHoveredIdx(nextIdx);
    triggerTemporaryLift(260);
    if (target && onSelect) onSelect(target.id);
    tabButtonRefs.current[nextIdx]?.focus();
  };

  return (
    <div
      className={`fixed bottom-[10px] left-1/2 -translate-x-1/2 z-50 w-[min(368px,calc(100vw-24px))] select-none ${className}`}
    >
      <div
        ref={barRef}
        role="tablist"
        aria-label={ariaLabel}
        onKeyDown={handleKeyDown}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={(e) => finishPointerDrag(e, false)}
        onPointerCancel={(e) => finishPointerDrag(e, true)}
        style={{ touchAction: "none" }}
        className="ios-liquid-bar relative h-[56px] w-full rounded-full px-[4px] flex items-center cursor-pointer overflow-visible"
      >
        {/* 1. Resting Bar Backdrop Layer (scrolled page mirror + lighter capsule refraction) */}
        <div
          aria-hidden="true"
          className="ios-liquid-bar-clip pointer-events-none absolute inset-0 overflow-hidden rounded-full"
        >
          <div className="ios-liquid-bar-refract-stage absolute inset-0">
            <div className="ecopulse-mirror-canvas absolute inset-0" />
            <div
              ref={barBgMirrorRef}
              className="pointer-events-none absolute top-0 left-0 will-change-transform opacity-90"
            >
              <div ref={barMirrorHostRef} className="ecopulse-mirror-host pointer-events-none" />
            </div>
          </div>
          {/* Frosted Emerald/Dew Bar Veil + Scroll-Boosted Specular Sheen */}
          <div className="ios-liquid-bar-frosted absolute inset-0 rounded-full" />
          <div
            ref={scrollSpecularRef}
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 rounded-full opacity-[0.22] transition-opacity duration-150"
            style={{
              background:
                "radial-gradient(105% 50% at 50% 0%, rgba(255,255,255,0.65) 0%, transparent 58%), radial-gradient(80% 42% at 50% 100%, rgba(34,211,238,0.42) 0%, transparent 62%)",
              boxShadow: "inset 0 1.5px 2px rgba(255,255,255,0.55)",
            }}
          />
        </div>

        {/* 2. Low-Contrast Resting Pill (visible when idle on an active main tab) */}
        <div
          ref={restingPillRef}
          aria-hidden="true"
          className="ios-liquid-resting-pill pointer-events-none absolute left-0 top-[4px] h-[48px] rounded-full z-10 will-change-transform"
        />

        {/* 3. Base Tab Track (Outline icons inactive, crisp label) */}
        <div className="relative z-20 flex w-full items-center">
          {safeTabs.map((tab, idx) => {
            const isSelected = tab.id === activeId;
            const showIdleFilled = isSelected && !lifted;
            return (
              <button
                key={tab.id}
                ref={(el) => {
                  tabButtonRefs.current[idx] = el;
                }}
                type="button"
                role="tab"
                aria-selected={isSelected}
                tabIndex={isSelected || (!hasActiveTab && idx === 0) ? 0 : -1}
                onClick={(e) => {
                  // Keyboard Enter/Space activation (pointer interactions are captured cleanly above)
                  if (e.detail === 0 && onSelect) {
                    setHoveredIdx(idx);
                    triggerTemporaryLift(260);
                    onSelect(tab.id);
                  }
                }}
                className={`relative flex-1 h-[48px] flex flex-col items-center justify-center gap-0.5 rounded-full focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 transition-colors duration-150 ${
                  showIdleFilled ? "ios-dock-tab-active" : "ios-dock-tab-idle"
                }`}
              >
                <span className="relative inline-flex items-center justify-center">
                  {renderTabGlyph(tab, showIdleFilled, "h-[18px] w-[18px]")}
                  {tab.badge > 0 && (
                    <span className="ios-dock-badge absolute -top-1 -right-2 min-w-[14px] h-[14px] px-1 rounded-full text-[8.5px] font-bold flex items-center justify-center">
                      {tab.badge > 99 ? "99+" : tab.badge}
                    </span>
                  )}
                </span>
                <span className="text-[9.5px] sm:text-[10px] font-semibold leading-none tracking-tight">
                  {tab.label}
                </span>
              </button>
            );
          })}
        </div>

        {/* 4. Lifted Liquid Glass Lens Bubble (~108px tall, ~1.45x slot wide, 1.35x mirror + RGB chromatic rim) */}
        <div
          ref={lensRef}
          aria-hidden="true"
          className="ios-liquid-lens-bubble pointer-events-none absolute top-0 left-0 z-30 overflow-hidden rounded-full will-change-transform opacity-0"
        >
          {/* SVG Prismatic Chromatic Aberration Stage (R:55, G:42, B:29, flat core t<0.44) */}
          <div className="ios-liquid-lens-refract-stage absolute inset-0">
            <div
              ref={lensZoomRef}
              className="absolute inset-0 origin-center will-change-transform"
            >
              <div
                ref={lensWorldRef}
                className="pointer-events-none absolute top-0 left-0 will-change-transform"
                style={{ width: `${barSize.width}px`, height: `${barSize.height}px` }}
              >
                {/* Mirror A: Live underlying page content aligned directly behind the floating bar */}
                <div
                  className="ecopulse-mirror-canvas pointer-events-none absolute"
                  style={{
                    left: -260,
                    top: -200,
                    width: barSize.width + 520,
                    height: barSize.height + 400,
                  }}
                />
                <div
                  ref={lensBgMirrorRef}
                  className="pointer-events-none absolute top-0 left-0 will-change-transform opacity-95"
                >
                  <div ref={lensMirrorHostRef} className="ecopulse-mirror-host pointer-events-none" />
                </div>

                {/* Subtle glass veil over magnified page mirror so tabs stay crisp */}
                <div
                  className="ios-liquid-lens-backdrop-veil pointer-events-none absolute inset-0 rounded-full"
                />

                {/* Mirror B: Active filled-icon tab track magnified inside the lens */}
                <div className="pointer-events-none relative flex h-full w-full items-center px-[4px]">
                  {safeTabs.map((tab) => (
                    <div
                      key={tab.id}
                      className="ios-dock-tab-magnified flex-1 h-[48px] flex flex-col items-center justify-center gap-0.5"
                    >
                      <span className="relative inline-flex items-center justify-center">
                        {renderTabGlyph(tab, true, "h-[18px] w-[18px]")}
                        {tab.badge > 0 && (
                          <span className="ios-dock-badge absolute -top-1 -right-2 min-w-[14px] h-[14px] px-1 rounded-full text-[8.5px] font-bold flex items-center justify-center">
                            {tab.badge > 99 ? "99+" : tab.badge}
                          </span>
                        )}
                      </span>
                      <span className="text-[9.5px] sm:text-[10px] font-bold leading-none tracking-tight">
                        {tab.label}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* Glossy Top/Bottom Specular Caustic & Thick Water-Glass Rim Highlights */}
          <div className="ios-liquid-lens-specular pointer-events-none absolute inset-0 rounded-full" />
        </div>
      </div>
    </div>
  );
}

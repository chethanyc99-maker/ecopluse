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
 * Reusable Apple iOS 26-style Liquid Glass Segmented Pill Toggle (2-4 options).
 *
 * Optics & Physics:
 * - Supports click, horizontal pointer drag (`setPointerCapture`, `touch-action: none`),
 *   keyboard arrows (`ArrowLeft`/`ArrowRight`/`Home`/`End`), and accessible `tablist`/`tab` roles.
 * - Inflates a lifted Liquid Glass magnifying lens (`1.32x` centered zoom + `#liquid-glass-lens-refract`
 *   RGB prismatic refraction) over the active option while dragging or toggling, with damped
 *   spring physics, rubber-band edge overscroll, and velocity-driven jelly squash-and-stretch.
 */
export default function LiquidToggle({
  options = [],
  value,
  onChange,
  disabled = false,
  size = "sm",
  ariaLabel = "Segmented option",
  className = "",
  allowReselect = false,
  fullWidth = false,
}) {
  const trackRef = useRef(null);
  const itemRefs = useRef([]);
  const restingThumbRef = useRef(null);
  const lensRef = useRef(null);
  const lensZoomRef = useRef(null);
  const lensWorldRef = useRef(null);
  const pulseTimerRef = useRef(null);

  const [trackBox, setTrackBox] = useState({ w: 140, h: 34 });
  const [metrics, setMetrics] = useState([]);
  const [lifted, setLifted] = useState(false);
  const [previewId, setPreviewId] = useState(null);

  const activeId = previewId ?? value;
  const rawIdx = options.findIndex((opt) => opt.id === activeId);
  const activeIndex = rawIdx;
  const activeOption = activeIndex >= 0 ? options[activeIndex] : null;

  const springRef = useRef({
    cx: 0,
    vcx: 0,
    targetCx: 0,
    w: 44,
    vw: 0,
    targetW: 44,
    h: 26,
    vh: 0,
    targetH: 26,
    mag: 1.0,
    vmag: 0,
    targetMag: 1.0,
    alpha: 0,
    valpha: 0,
    targetAlpha: 0,
    initialized: false,
    rafId: null,
    lastTime: 0,
  });

  const dragRef = useRef({
    active: false,
    pointerId: null,
    startClientX: 0,
    lastClientX: 0,
    startCx: 0,
    pickedIdx: 0,
    moved: false,
    handledByPointerAt: 0,
  });

  const measureItems = useCallback(() => {
    const track = trackRef.current;
    if (track) {
      setTrackBox((prev) =>
        Math.abs(prev.w - track.offsetWidth) < 0.5 &&
        Math.abs(prev.h - track.offsetHeight) < 0.5
          ? prev
          : { w: track.offsetWidth, h: track.offsetHeight }
      );
    }
    const next = options.map((_, idx) => {
      const el = itemRefs.current[idx];
      if (!el) return { x: 0, w: 0 };
      return { x: el.offsetLeft, w: el.offsetWidth };
    });
    setMetrics(next);
  }, [options]);

  useLayoutEffect(() => {
    measureItems();
  }, [measureItems, value, size]);

  useEffect(() => {
    const track = trackRef.current;
    if (!track || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => measureItems());
    ro.observe(track);
    itemRefs.current.forEach((el) => {
      if (el) ro.observe(el);
    });
    return () => ro.disconnect();
  }, [measureItems]);

  const optionCenterAt = useCallback(
    (idx) => {
      const m = metrics[idx] || metrics[0];
      if (!m) return 24;
      return m.x + m.w / 2;
    },
    [metrics]
  );

  const findNearestOptionAtCenter = useCallback(
    (centerX) => {
      let bestIdx = 0;
      let bestDist = Infinity;
      metrics.forEach((m, idx) => {
        if (!m || m.w <= 0) return;
        const mid = m.x + m.w / 2;
        const d = Math.abs(centerX - mid);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = idx;
        }
      });
      return bestIdx;
    },
    [metrics]
  );

  const findOptionAtClientX = useCallback(
    (clientX) => {
      const track = trackRef.current;
      if (!track || metrics.length === 0) return activeIndex;
      const rect = track.getBoundingClientRect();
      const relX = clientX - rect.left;
      const directIdx = metrics.findIndex((m) => relX >= m.x && relX <= m.x + m.w);
      if (directIdx !== -1) return directIdx;
      return findNearestOptionAtCenter(relX);
    },
    [metrics, activeIndex, findNearestOptionAtCenter]
  );

  const applyFrame = useCallback(
    (st, reduced) => {
      const padY = size === "md" ? 6 : 4;
      const trackH = trackBox.h || (size === "md" ? 42 : 32);
      const restH = Math.max(20, trackH - padY * 2);

      const speed = Math.abs(st.vcx);
      const stretch = reduced ? 0 : Math.min(0.14, speed * 0.0002);
      const sx = 1 + stretch;
      const sy = Math.max(0.88, 1 - stretch * 0.45);

      const lensLeft = st.cx - st.w / 2;
      const lensTop = trackH / 2 - st.h / 2;

      if (lensRef.current) {
        lensRef.current.style.width = `${st.w.toFixed(2)}px`;
        lensRef.current.style.height = `${st.h.toFixed(2)}px`;
        lensRef.current.style.opacity = `${Math.max(0, Math.min(1, st.alpha)).toFixed(3)}`;
        lensRef.current.style.transform = `translate3d(${lensLeft.toFixed(
          2
        )}px, ${lensTop.toFixed(2)}px, 0px) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
      }

      if (lensZoomRef.current) {
        lensZoomRef.current.style.transform = `scale(${(reduced ? 1 : st.mag).toFixed(4)})`;
      }

      if (lensWorldRef.current) {
        lensWorldRef.current.style.transform = `translate3d(${(-lensLeft).toFixed(
          2
        )}px, ${(-lensTop).toFixed(2)}px, 0px)`;
      }

      if (restingThumbRef.current) {
        const nearestIdx = findNearestOptionAtCenter(st.cx);
        const slotW = metrics[nearestIdx]?.w || st.w;
        const restLeft = st.cx - slotW / 2;
        const restOpacity = activeIndex < 0 ? 0 : Math.max(0, 1 - st.alpha * 1.15);
        restingThumbRef.current.style.width = `${slotW.toFixed(2)}px`;
        restingThumbRef.current.style.height = `${restH.toFixed(2)}px`;
        restingThumbRef.current.style.opacity = `${restOpacity.toFixed(3)}`;
        restingThumbRef.current.style.transform = `translate3d(${restLeft.toFixed(
          2
        )}px, 0px, 0px)`;
      }
    },
    [activeIndex, metrics, size, trackBox.h, findNearestOptionAtCenter]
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
      applyFrame(st, reduced);
      return;
    }

    st.lastTime = performance.now();

    const step = (now) => {
      const dt = Math.min(0.032, Math.max(0.004, (now - st.lastTime) / 1000));
      st.lastTime = now;

      const stepVar = (val, vel, target, k, d) => {
        const a = k * (target - val) - d * vel;
        const nextVel = vel + a * dt;
        const nextVal = val + nextVel * dt;
        return [nextVal, nextVel];
      };

      const kPos = dragRef.current.active ? 540 : 285;
      const dPos = dragRef.current.active ? 28 : 16.5;

      [st.cx, st.vcx] = stepVar(st.cx, st.vcx, st.targetCx, kPos, dPos);
      [st.w, st.vw] = stepVar(st.w, st.vw, st.targetW, 275, 16);
      [st.h, st.vh] = stepVar(st.h, st.vh, st.targetH, 275, 16);
      [st.mag, st.vmag] = stepVar(st.mag, st.vmag, st.targetMag, 275, 16);
      [st.alpha, st.valpha] = stepVar(st.alpha, st.valpha, st.targetAlpha, 340, 23);

      applyFrame(st, false);

      const settled =
        !dragRef.current.active &&
        Math.abs(st.targetCx - st.cx) < 0.2 &&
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
        applyFrame(st, false);
        st.rafId = null;
      } else {
        st.rafId = requestAnimationFrame(step);
      }
    };

    st.rafId = requestAnimationFrame(step);
  }, [applyFrame]);

  useLayoutEffect(() => {
    if (dragRef.current.active) return;
    const m = metrics[activeIndex >= 0 ? activeIndex : 0];
    if (!m || m.w <= 0) return;

    const padY = size === "md" ? 6 : 4;
    const trackH = trackBox.h || (size === "md" ? 42 : 32);
    const restH = Math.max(20, trackH - padY * 2);
    const liftedH = size === "md" ? trackH + 22 : trackH + 16;
    const liftedW = Math.min(
      Math.max(m.w + 18, trackBox.w * 0.92),
      Math.max(m.w * 1.32, m.w + 14)
    );

    const st = springRef.current;
    st.targetCx = m.x + m.w / 2;

    if (lifted) {
      st.targetW = liftedW;
      st.targetH = liftedH;
      st.targetMag = 1.32;
      st.targetAlpha = 1;
    } else {
      st.targetW = m.w;
      st.targetH = restH;
      st.targetMag = 1.0;
      st.targetAlpha = 0;
    }

    startSpring();
  }, [activeIndex, metrics, lifted, size, trackBox.h, trackBox.w, startSpring]);

  useEffect(() => {
    return () => {
      if (pulseTimerRef.current) clearTimeout(pulseTimerRef.current);
      if (springRef.current.rafId) cancelAnimationFrame(springRef.current.rafId);
    };
  }, []);

  const triggerPulse = useCallback((ms = 240) => {
    if (prefersReducedMotion()) return;
    if (pulseTimerRef.current) clearTimeout(pulseTimerRef.current);
    setLifted(true);
    pulseTimerRef.current = setTimeout(() => {
      setLifted(false);
    }, ms);
  }, []);

  const selectIndex = useCallback(
    (idx) => {
      const opt = options[idx];
      if (!opt || disabled) return;
      triggerPulse(240);
      if (opt.id !== value || allowReselect) {
        onChange?.(opt.id);
      }
    },
    [options, value, disabled, onChange, triggerPulse, allowReselect]
  );

  const rubberBandCenter = useCallback(
    (rawCx) => {
      if (metrics.length === 0) return rawCx;
      const minCx = metrics[0].x + metrics[0].w / 2;
      const last = metrics[metrics.length - 1];
      const maxCx = last.x + last.w / 2;
      if (rawCx < minCx) {
        const over = rawCx - minCx;
        return minCx + (over * 0.28) / (1 + Math.abs(over) / 90);
      }
      if (rawCx > maxCx) {
        const over = rawCx - maxCx;
        return maxCx + (over * 0.28) / (1 + Math.abs(over) / 90);
      }
      return rawCx;
    },
    [metrics]
  );

  const handlePointerDown = (e) => {
    if (disabled || e.button > 0) return;
    const track = trackRef.current;
    if (!track || metrics.length === 0) return;

    if (pulseTimerRef.current) {
      clearTimeout(pulseTimerRef.current);
      pulseTimerRef.current = null;
    }

    const pickedIdx = findOptionAtClientX(e.clientX);
    const startCx = optionCenterAt(pickedIdx);
    const m = metrics[pickedIdx] || metrics[activeIndex] || { x: 4, w: 40 };

    dragRef.current = {
      active: true,
      pointerId: e.pointerId,
      startClientX: e.clientX,
      lastClientX: e.clientX,
      startCx,
      pickedIdx,
      moved: false,
      handledByPointerAt: dragRef.current.handledByPointerAt || 0,
    };

    try {
      track.setPointerCapture(e.pointerId);
    } catch {
      // Ignore if capture unsupported
    }

    setPreviewId(options[pickedIdx]?.id ?? null);
    setLifted(true);

    const trackH = trackBox.h || (size === "md" ? 42 : 32);
    const liftedH = size === "md" ? trackH + 22 : trackH + 16;
    const liftedW = Math.min(
      Math.max(m.w + 18, trackBox.w * 0.92),
      Math.max(m.w * 1.32, m.w + 14)
    );

    const st = springRef.current;
    st.targetCx = startCx;
    st.targetW = liftedW;
    st.targetH = liftedH;
    st.targetMag = 1.32;
    st.targetAlpha = 1;
    startSpring();
  };

  const handlePointerMove = (e) => {
    if (!dragRef.current.active || dragRef.current.pointerId !== e.pointerId) return;
    if (metrics.length === 0) return;

    const deltaX = e.clientX - dragRef.current.startClientX;
    dragRef.current.lastClientX = e.clientX;
    if (Math.abs(deltaX) > 10) {
      dragRef.current.moved = true;
    }

    const nextCx = rubberBandCenter(dragRef.current.startCx + deltaX);
    const nearestIdx = findNearestOptionAtCenter(nextCx);
    const m = metrics[nearestIdx] || metrics[0];
    setPreviewId(options[nearestIdx]?.id ?? null);

    const trackH = trackBox.h || (size === "md" ? 42 : 32);
    const liftedW = Math.min(
      Math.max(m.w + 18, trackBox.w * 0.92),
      Math.max(m.w * 1.32, m.w + 14)
    );

    const st = springRef.current;
    st.targetCx = nextCx;
    st.targetW = liftedW;
    st.targetH = size === "md" ? trackH + 22 : trackH + 16;
    startSpring();
  };

  const finishPointerDrag = (e, cancelled = false) => {
    if (!dragRef.current.active || dragRef.current.pointerId !== e.pointerId) return;
    const track = trackRef.current;
    try {
      if (track?.hasPointerCapture?.(e.pointerId)) {
        track.releasePointerCapture(e.pointerId);
      }
    } catch {
      // Ignore
    }

    const didDrag = dragRef.current.moved;
    const fallbackIdx = dragRef.current.pickedIdx;
    dragRef.current.active = false;
    dragRef.current.handledByPointerAt = performance.now();

    const targetIdx = cancelled
      ? activeIndex
      : didDrag
      ? findNearestOptionAtCenter(springRef.current.targetCx)
      : (() => {
          const hit = findOptionAtClientX(e.clientX);
          return hit >= 0 ? hit : fallbackIdx;
        })();

    setPreviewId(null);

    if (!cancelled) {
      const opt = options[targetIdx];
      if (opt && !disabled) {
        if (opt.id !== value || allowReselect) {
          onChange?.(opt.id);
        }
        if (!didDrag && opt.id !== value) {
          springRef.current.targetCx = optionCenterAt(targetIdx);
          startSpring();
          triggerPulse(230);
          return;
        }
      }
    }

    setLifted(false);
  };

  const handleKeyDown = (e) => {
    if (disabled || options.length < 2) return;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      selectIndex((activeIndex + 1) % options.length);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      selectIndex((activeIndex - 1 + options.length) % options.length);
    } else if (e.key === "Home") {
      e.preventDefault();
      selectIndex(0);
    } else if (e.key === "End") {
      e.preventDefault();
      selectIndex(options.length - 1);
    }
  };

  const isAmber = activeOption?.accent === "amber";
  const padClass = size === "md" ? "p-1.5" : "p-1";
  const btnSizeClass =
    size === "md" ? "px-3.5 py-2 text-xs" : "px-2.5 py-1 text-[11px] sm:text-xs";

  return (
    <div
      ref={trackRef}
      role="tablist"
      aria-label={ariaLabel}
      onKeyDown={handleKeyDown}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={(e) => finishPointerDrag(e, false)}
      onPointerCancel={(e) => finishPointerDrag(e, true)}
      style={{ touchAction: "none" }}
      className={`liquid-glass-track relative items-center select-none overflow-visible ${
        fullWidth ? "flex w-full" : "inline-flex"
      } ${padClass} ${disabled ? "opacity-65 cursor-wait" : "cursor-pointer"} ${className}`}
    >
      {/* Resting Low-Contrast Glass Pill */}
      <div
        ref={restingThumbRef}
        aria-hidden="true"
        className={`liquid-glass-thumb pointer-events-none absolute left-0 ${
          size === "md" ? "top-1.5 bottom-1.5" : "top-1 bottom-1"
        } z-0 will-change-transform ${isAmber ? "liquid-glass-thumb-amber" : ""}`}
      />

      {/* Base Interactive Segment Tabs */}
      {options.map((opt, idx) => {
        const isCurrent = opt.id === activeId;
        const Icon = opt.icon;
        return (
          <button
            key={opt.id}
            ref={(el) => {
              itemRefs.current[idx] = el;
            }}
            type="button"
            role="tab"
            aria-selected={opt.id === value}
            tabIndex={opt.id === value || idx === 0 ? 0 : -1}
            disabled={disabled}
            onClick={(e) => {
              if (
                e.detail === 0 ||
                performance.now() - dragRef.current.handledByPointerAt > 350
              ) {
                selectIndex(idx);
              }
            }}
            className={`relative z-10 inline-flex items-center justify-center gap-1.5 rounded-full font-semibold whitespace-nowrap transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70 ${
              fullWidth ? "flex-1" : ""
            } ${btnSizeClass} ${
              isCurrent
                ? isAmber
                  ? "text-amber-100"
                  : "text-white"
                : "text-emerald-200/75 hover:text-white"
            }`}
          >
            {Icon && (
              <Icon
                className="h-3.5 w-3.5 shrink-0"
                strokeWidth={isCurrent && !lifted ? 2.2 : 1.8}
              />
            )}
            <span>{opt.label}</span>
            {opt.badge > 0 && (
              <span className="rounded-full bg-[#F06464]/20 border border-[#F06464]/45 px-1.5 py-0.5 font-mono text-[10px] font-bold leading-none text-[#F06464]">
                {opt.badge}
              </span>
            )}
          </button>
        );
      })}

      {/* Lifted Refractive Magnifying Lens Bubble (shared optics with tab bar) */}
      <div
        ref={lensRef}
        aria-hidden="true"
        className={`ios-liquid-lens-bubble pointer-events-none absolute left-0 top-0 z-20 overflow-hidden rounded-full will-change-transform opacity-0 ${
          isAmber ? "liquid-glass-thumb-amber" : ""
        }`}
      >
        <div className="ios-liquid-lens-refract-stage absolute inset-0">
          <div
            ref={lensZoomRef}
            className="absolute inset-0 origin-center will-change-transform"
          >
            <div
              ref={lensWorldRef}
              className="pointer-events-none absolute top-0 left-0 will-change-transform"
              style={{ width: `${trackBox.w}px`, height: `${trackBox.h}px` }}
            >
              {/* Frosted track glass backdrop plate inside lens */}
              <div
                className="ecopulse-mirror-canvas pointer-events-none absolute rounded-full opacity-90"
                style={{ inset: -16 }}
              />
              <div
                className={`ios-liquid-lens-backdrop-veil pointer-events-none absolute inset-0 rounded-full ${
                  isAmber ? "bg-amber-500/20" : ""
                }`}
              />

              {/* Aligned magnified options track */}
              {options.map((opt, idx) => {
                const m = metrics[idx];
                const Icon = opt.icon;
                return (
                  <div
                    key={opt.id}
                    style={
                      m && m.w > 0
                        ? {
                            position: "absolute",
                            left: `${m.x}px`,
                            width: `${m.w}px`,
                            top: size === "md" ? "6px" : "4px",
                            bottom: size === "md" ? "6px" : "4px",
                          }
                        : undefined
                    }
                    className={`inline-flex items-center justify-center gap-1.5 rounded-full font-bold whitespace-nowrap ${
                      isAmber
                        ? "text-amber-200"
                        : "ios-dock-tab-magnified"
                    } ${btnSizeClass}`}
                  >
                    {Icon && (
                      <Icon
                        className="h-3.5 w-3.5 shrink-0"
                        strokeWidth={2.25}
                        fill="currentColor"
                        fillOpacity={0.26}
                      />
                    )}
                    <span>{opt.label}</span>
                    {opt.badge > 0 && (
                      <span className="rounded-full bg-[#F06464]/20 border border-[#F06464]/45 px-1.5 py-0.5 font-mono text-[10px] font-bold leading-none text-[#F06464]">
                        {opt.badge}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Glossy Water-Droplet Specular Highlights */}
        <div className="ios-liquid-lens-specular pointer-events-none absolute inset-0 rounded-full" />
      </div>
    </div>
  );
}

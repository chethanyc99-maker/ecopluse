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

const TRACK_W = 64;
const TRACK_H = 36;
const PAD_X = 3;
const REST_W = 34;
const REST_H = 30;
const STRETCH_W = 44;
const STRETCH_H = 36;

/**
 * Apple iOS 26-style Liquid Glass On/Off Switch (64x36px capsule track).
 *
 * Pressing or dragging stretches the thumb from 34px -> 44px and turns it into
 * a clear, refractive water-glass droplet showing the underlying track/background
 * optics with inner specular rim highlights and damped spring snap on release.
 */
export default function LiquidSwitch({
  checked = false,
  onChange,
  disabled = false,
  ariaLabel = "Toggle setting",
  id,
  className = "",
}) {
  const trackRef = useRef(null);
  const thumbRef = useRef(null);
  const solidThumbLayerRef = useRef(null);
  const dropletStageRef = useRef(null);
  const mirrorWorldRef = useRef(null);
  const mirrorZoomRef = useRef(null);
  const pulseTimerRef = useRef(null);

  const [lifted, setLifted] = useState(false);

  const springRef = useRef({
    x: checked ? TRACK_W - PAD_X - REST_W : PAD_X,
    vx: 0,
    targetX: checked ? TRACK_W - PAD_X - REST_W : PAD_X,
    w: REST_W,
    vw: 0,
    targetW: REST_W,
    h: REST_H,
    vh: 0,
    targetH: REST_H,
    droplet: 0,
    vdroplet: 0,
    targetDroplet: 0,
    initialized: false,
    rafId: null,
    lastTs: 0,
  });

  const dragRef = useRef({
    active: false,
    pointerId: null,
    startClientX: 0,
    startX: 0,
    moved: false,
  });

  const restXForState = useCallback(
    (isOn) => (isOn ? TRACK_W - PAD_X - REST_W : PAD_X),
    []
  );

  const stretchXForState = useCallback(
    (isOn) => (isOn ? TRACK_W - 1 - STRETCH_W : 1),
    []
  );

  const applyFrame = useCallback((st, reduced) => {
    const thumb = thumbRef.current;
    const solid = solidThumbLayerRef.current;
    const droplet = dropletStageRef.current;
    const world = mirrorWorldRef.current;
    const zoom = mirrorZoomRef.current;

    const topY = (TRACK_H - st.h) / 2;
    const speed = Math.abs(st.vx);
    const velStretch = reduced ? 0 : Math.min(0.14, speed * 0.00028);
    const sx = 1 + velStretch;
    const sy = Math.max(0.88, 1 - velStretch * 0.4);
    const glassBlend = Math.max(0, Math.min(1, st.droplet));

    if (thumb) {
      thumb.style.width = `${st.w.toFixed(2)}px`;
      thumb.style.height = `${st.h.toFixed(2)}px`;
      thumb.style.transform = `translate3d(${st.x.toFixed(2)}px, ${topY.toFixed(
        2
      )}px, 0px) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
    }

    if (solid) {
      solid.style.opacity = `${(1 - glassBlend * 0.86).toFixed(3)}`;
    }

    if (droplet) {
      droplet.style.opacity = `${glassBlend.toFixed(3)}`;
    }

    if (world) {
      world.style.transform = `translate3d(${(-st.x).toFixed(2)}px, ${(-topY).toFixed(
        2
      )}px, 0px)`;
    }

    if (zoom) {
      const mag = reduced ? 1 : 1 + glassBlend * 0.24;
      zoom.style.transform = `scale(${mag.toFixed(4)})`;
    }
  }, []);

  const startSpring = useCallback(() => {
    const st = springRef.current;
    if (st.rafId) return;

    const reduced = prefersReducedMotion();
    if (reduced || !st.initialized) {
      st.x = st.targetX;
      st.w = st.targetW;
      st.h = st.targetH;
      st.droplet = st.targetDroplet;
      st.vx = 0;
      st.vw = 0;
      st.vh = 0;
      st.vdroplet = 0;
      st.initialized = true;
      applyFrame(st, reduced);
      return;
    }

    st.lastTs = performance.now();

    const tick = (now) => {
      const dt = Math.min(0.032, Math.max(0.004, (now - st.lastTs) / 1000));
      st.lastTs = now;

      const stepVar = (val, vel, target, k, d) => {
        const a = k * (target - val) - d * vel;
        const nextVel = vel + a * dt;
        const nextVal = val + nextVel * dt;
        return [nextVal, nextVel];
      };

      const kPos = dragRef.current.active ? 560 : 320;
      const dPos = dragRef.current.active ? 28 : 17.5;

      [st.x, st.vx] = stepVar(st.x, st.vx, st.targetX, kPos, dPos);
      [st.w, st.vw] = stepVar(st.w, st.vw, st.targetW, 290, 16);
      [st.h, st.vh] = stepVar(st.h, st.vh, st.targetH, 290, 16);
      [st.droplet, st.vdroplet] = stepVar(
        st.droplet,
        st.vdroplet,
        st.targetDroplet,
        340,
        22
      );

      applyFrame(st, false);

      const settled =
        !dragRef.current.active &&
        Math.abs(st.targetX - st.x) < 0.15 &&
        Math.abs(st.targetW - st.w) < 0.2 &&
        Math.abs(st.targetH - st.h) < 0.2 &&
        Math.abs(st.targetDroplet - st.droplet) < 0.01 &&
        Math.abs(st.vx) < 1.5 &&
        Math.abs(st.vw) < 1.5;

      if (settled) {
        st.x = st.targetX;
        st.w = st.targetW;
        st.h = st.targetH;
        st.droplet = st.targetDroplet;
        st.vx = 0;
        st.vw = 0;
        st.vh = 0;
        st.vdroplet = 0;
        applyFrame(st, false);
        st.rafId = null;
      } else {
        st.rafId = requestAnimationFrame(tick);
      }
    };

    st.rafId = requestAnimationFrame(tick);
  }, [applyFrame]);

  useLayoutEffect(() => {
    if (dragRef.current.active) return;
    const st = springRef.current;

    if (lifted) {
      st.targetX = stretchXForState(checked);
      st.targetW = STRETCH_W;
      st.targetH = STRETCH_H;
      st.targetDroplet = 1;
    } else {
      st.targetX = restXForState(checked);
      st.targetW = REST_W;
      st.targetH = REST_H;
      st.targetDroplet = 0;
    }

    startSpring();
  }, [checked, lifted, restXForState, stretchXForState, startSpring]);

  useEffect(() => {
    return () => {
      if (pulseTimerRef.current) clearTimeout(pulseTimerRef.current);
      if (springRef.current.rafId) cancelAnimationFrame(springRef.current.rafId);
    };
  }, []);

  const triggerTogglePulse = useCallback((duration = 250) => {
    if (prefersReducedMotion()) return;
    if (pulseTimerRef.current) clearTimeout(pulseTimerRef.current);
    setLifted(true);
    pulseTimerRef.current = setTimeout(() => {
      setLifted(false);
    }, duration);
  }, []);

  const rubberBandX = useCallback((rawX) => {
    const minX = 1;
    const maxX = TRACK_W - 1 - STRETCH_W;
    if (rawX < minX) {
      const over = rawX - minX;
      return minX + (over * 0.24) / (1 + Math.abs(over) / 36);
    }
    if (rawX > maxX) {
      const over = rawX - maxX;
      return maxX + (over * 0.24) / (1 + Math.abs(over) / 36);
    }
    return rawX;
  }, []);

  const handlePointerDown = (e) => {
    if (disabled) return;
    if (e.pointerType === "mouse" && e.button !== 0) return;

    if (pulseTimerRef.current) {
      clearTimeout(pulseTimerRef.current);
      pulseTimerRef.current = null;
    }

    const startX = stretchXForState(checked);
    dragRef.current = {
      active: true,
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startX,
      moved: false,
    };

    try {
      trackRef.current?.setPointerCapture(e.pointerId);
    } catch {
      // Ignore synthetic events
    }

    setLifted(true);
    const st = springRef.current;
    st.targetX = startX;
    st.targetW = STRETCH_W;
    st.targetH = STRETCH_H;
    st.targetDroplet = 1;
    startSpring();
  };

  const handlePointerMove = (e) => {
    if (!dragRef.current.active || disabled) return;
    const dx = e.clientX - dragRef.current.startClientX;
    if (Math.abs(dx) > 3) {
      dragRef.current.moved = true;
    }
    springRef.current.targetX = rubberBandX(dragRef.current.startX + dx);
    startSpring();
  };

  const finishPointerDrag = (e, cancelled = false) => {
    if (!dragRef.current.active) return;
    const didMove = dragRef.current.moved;
    dragRef.current.active = false;

    try {
      if (trackRef.current && trackRef.current.hasPointerCapture(e.pointerId)) {
        trackRef.current.releasePointerCapture(e.pointerId);
      }
    } catch {
      // Ignore
    }

    if (!cancelled && !disabled && onChange) {
      if (didMove) {
        const currentCenter = springRef.current.x + springRef.current.w / 2;
        const nextChecked = currentCenter >= TRACK_W / 2;
        if (nextChecked !== checked) {
          onChange(nextChecked);
        }
      } else {
        onChange(!checked);
        triggerTogglePulse(230);
        return;
      }
    }

    setLifted(false);
  };

  const handleKeyDown = (e) => {
    if (disabled) return;
    if (e.key === "ArrowRight" && !checked) {
      e.preventDefault();
      triggerTogglePulse(230);
      onChange?.(true);
    } else if (e.key === "ArrowLeft" && checked) {
      e.preventDefault();
      triggerTogglePulse(230);
      onChange?.(false);
    }
  };

  return (
    <button
      ref={trackRef}
      id={id}
      type="button"
      role="switch"
      aria-checked={Boolean(checked)}
      aria-label={ariaLabel}
      disabled={disabled}
      onKeyDown={handleKeyDown}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={(e) => finishPointerDrag(e, false)}
      onPointerCancel={(e) => finishPointerDrag(e, true)}
      onClick={(e) => {
        if (e.detail === 0 && !disabled && onChange) {
          triggerTogglePulse(230);
          onChange(!checked);
        }
      }}
      style={{ touchAction: "none" }}
      className={`ios-liquid-switch-track relative inline-flex w-[64px] h-[36px] shrink-0 items-center rounded-full focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/80 transition-colors duration-200 ${
        checked ? "ios-liquid-switch-on" : "ios-liquid-switch-off"
      } ${disabled ? "opacity-55 cursor-not-allowed" : "cursor-pointer"} ${className}`}
    >
      {/* Internal On / Off Track Markings & Border Seam */}
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 flex items-center justify-between px-[11px] overflow-hidden rounded-full"
      >
        <span
          className={`h-[10px] w-[1.5px] rounded-full transition-opacity duration-200 ${
            checked ? "bg-white/80 opacity-100" : "opacity-0"
          }`}
        />
        <span
          className={`h-[9px] w-[9px] rounded-full border-[1.5px] transition-opacity duration-200 ${
            !checked ? "border-emerald-200/45 light-switch-ring opacity-100" : "opacity-0"
          }`}
        />
      </span>

      {/* Stretchy Thumb -> Clear Refractive Liquid Glass Droplet */}
      <span
        ref={thumbRef}
        aria-hidden="true"
        className="pointer-events-none absolute left-0 top-0 rounded-full overflow-hidden will-change-transform"
        style={{
          width: `${REST_W}px`,
          height: `${REST_H}px`,
        }}
      >
        {/* Crisp Rest State Thumb Fill */}
        <span
          ref={solidThumbLayerRef}
          className="ios-liquid-switch-thumb-solid absolute inset-0 rounded-full"
        />

        {/* Clear Refractive Liquid Droplet Stage (aligned live track + chromatic refraction) */}
        <span
          ref={dropletStageRef}
          className="ios-liquid-switch-droplet-stage absolute inset-0 rounded-full opacity-0"
        >
          <span
            ref={mirrorZoomRef}
            className="absolute inset-0 block origin-center will-change-transform"
          >
            <span
              ref={mirrorWorldRef}
              className="pointer-events-none absolute left-0 top-0 block w-[64px] h-[36px] will-change-transform"
            >
              <span
                className={`absolute inset-0 rounded-full ${
                  checked ? "ios-liquid-switch-on" : "ios-liquid-switch-off"
                }`}
              />
              <span className="absolute inset-0 flex items-center justify-between px-[11px]">
                <span
                  className={`h-[10px] w-[2px] rounded-full ${
                    checked ? "bg-white/95" : "opacity-0"
                  }`}
                />
                <span
                  className={`h-[9px] w-[9px] rounded-full border-[1.5px] ${
                    !checked ? "border-emerald-200/65 light-switch-ring" : "opacity-0"
                  }`}
                />
              </span>
            </span>
          </span>
        </span>

        {/* Glossy Water-Droplet Specular Caustic & Inner Rim Highlights */}
        <span className="ios-liquid-switch-thumb-rim pointer-events-none absolute inset-0 rounded-full" />
      </span>
    </button>
  );
}

import React, { useEffect, useState } from "react";

/**
 * Generates an offscreen procedural capsule Signed Distance Field (SDF) displacement map.
 * Flat central interior (`t < 0.44`) preserves crisp zoomed typography/icons; curved outer
 * meniscus (`t` in `0.44..1.0`) encodes surface normals around `128` into R/G channels.
 */
function buildCapsuleSdfDataUrl({
  width,
  height,
  cornerRadius,
  flatThreshold = 0.44,
  curvePower = 1.75,
  invertNormals = true,
  centerGain = 0,
}) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";

  const img = ctx.createImageData(width, height);
  const data = img.data;
  const halfW = width / 2;
  const halfH = height / 2;
  const radius = Math.min(cornerRadius, halfW, halfH);
  const innerHalfW = Math.max(0, halfW - radius);
  const innerHalfH = Math.max(0, halfH - radius);
  const maxInternalDepth = halfH;

  for (let y = 0; y < height; y += 1) {
    const py = y + 0.5 - halfH;
    const absY = Math.abs(py);
    const qy = absY - innerHalfH;
    const sy = py >= 0 ? 1 : -1;

    for (let x = 0; x < width; x += 1) {
      const px = x + 0.5 - halfW;
      const absX = Math.abs(px);
      const qx = absX - innerHalfW;
      const sx = px >= 0 ? 1 : -1;

      const outX = Math.max(qx, 0);
      const outY = Math.max(qy, 0);
      const outLen = Math.hypot(outX, outY);
      const inDist = Math.min(Math.max(qx, qy), 0);
      const sdf = outLen + inDist - radius;

      let r = 128;
      let g = 128;

      if (sdf <= 0) {
        const t = Math.max(0, Math.min(1, 1 - Math.abs(sdf) / maxInternalDepth));

        let nx = 0;
        let ny = 0;
        if (outLen > 1e-4) {
          nx = (outX / outLen) * sx;
          ny = (outY / outLen) * sy;
        } else {
          const radialLen = Math.hypot(px / halfW, py / halfH);
          if (radialLen > 1e-4) {
            nx = px / halfW / radialLen;
            ny = py / halfH / radialLen;
          }
        }

        let strength = 0;
        if (t < flatThreshold) {
          strength = centerGain > 0 ? centerGain * (t / flatThreshold) : 0;
        } else {
          const u = (t - flatThreshold) / Math.max(0.01, 1 - flatThreshold);
          strength = centerGain + (1 - centerGain) * Math.pow(u, curvePower);
        }

        const edgeAA = Math.min(1, Math.abs(sdf) / 1.5);
        const dir = invertNormals ? -1 : 1;
        const mag = strength * edgeAA * 124 * dir;

        r = Math.round(Math.max(0, Math.min(255, 128 + nx * mag)));
        g = Math.round(Math.max(0, Math.min(255, 128 + ny * mag)));
      }

      const idx = (y * width + x) * 4;
      data[idx] = r;
      data[idx + 1] = g;
      data[idx + 2] = 128;
      data[idx + 3] = 255;
    }
  }

  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL("image/png");
}

function PrismaticCapsuleFilter({ id, mapUrl, scales }) {
  const [scaleR, scaleG, scaleB] = scales;
  const mapResult = `${id}-map`;
  return (
    <filter
      id={id}
      x="0"
      y="0"
      width="100%"
      height="100%"
      colorInterpolationFilters="sRGB"
    >
      {mapUrl ? (
        <>
          <feImage
            href={mapUrl}
            x="0"
            y="0"
            width="100%"
            height="100%"
            preserveAspectRatio="none"
            result={mapResult}
          />

          <feDisplacementMap
            in="SourceGraphic"
            in2={mapResult}
            scale={scaleR}
            xChannelSelector="R"
            yChannelSelector="G"
            result="dispRed"
          />
          <feColorMatrix
            in="dispRed"
            type="matrix"
            values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0"
            result="isolatedRed"
          />

          <feDisplacementMap
            in="SourceGraphic"
            in2={mapResult}
            scale={scaleG}
            xChannelSelector="R"
            yChannelSelector="G"
            result="dispGreen"
          />
          <feColorMatrix
            in="dispGreen"
            type="matrix"
            values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0"
            result="isolatedGreen"
          />

          <feDisplacementMap
            in="SourceGraphic"
            in2={mapResult}
            scale={scaleB}
            xChannelSelector="R"
            yChannelSelector="G"
            result="dispBlue"
          />
          <feColorMatrix
            in="dispBlue"
            type="matrix"
            values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0"
            result="isolatedBlue"
          />

          <feComposite
            in="isolatedRed"
            in2="isolatedGreen"
            operator="arithmetic"
            k1="0"
            k2="1"
            k3="1"
            k4="0"
            result="compRG"
          />
          <feComposite
            in="compRG"
            in2="isolatedBlue"
            operator="arithmetic"
            k1="0"
            k2="1"
            k3="1"
            k4="0"
          />
        </>
      ) : null}
    </filter>
  );
}

export default function LiquidGlassDefs() {
  const [maps, setMaps] = useState({ bevel: "", lens: "", bar: "" });

  useEffect(() => {
    if (typeof document === "undefined") return;
    try {
      const bevel = buildCapsuleSdfDataUrl({
        width: 256,
        height: 128,
        cornerRadius: 32,
        flatThreshold: 0.42,
        curvePower: 1.55,
        invertNormals: false,
        centerGain: 0.24,
      });

      const lens = buildCapsuleSdfDataUrl({
        width: 256,
        height: 144,
        cornerRadius: 72,
        flatThreshold: 0.44,
        curvePower: 1.75,
        invertNormals: true,
        centerGain: 0,
      });

      const bar = buildCapsuleSdfDataUrl({
        width: 512,
        height: 96,
        cornerRadius: 48,
        flatThreshold: 0.44,
        curvePower: 1.75,
        invertNormals: true,
        centerGain: 0,
      });

      setMaps({ bevel, lens, bar });
    } catch {
      // CSS glass fallbacks remain active
    }
  }, []);

  return (
    <svg
      aria-hidden="true"
      style={{
        position: "fixed",
        width: 0,
        height: 0,
        pointerEvents: "none",
        overflow: "hidden",
      }}
    >
      <defs>
        {/* Subtle achromatic bevel refraction for secondary dashboard cards/tooltips */}
        <filter
          id="liquid-glass-bevel"
          x="-12%"
          y="-12%"
          width="124%"
          height="124%"
          colorInterpolationFilters="sRGB"
        >
          {maps.bevel ? (
            <>
              <feImage
                href={maps.bevel}
                x="0"
                y="0"
                width="100%"
                height="100%"
                preserveAspectRatio="none"
                result="sdfBevelMap"
              />
              <feDisplacementMap
                in="SourceGraphic"
                in2="sdfBevelMap"
                scale="28"
                xChannelSelector="R"
                yChannelSelector="G"
              />
            </>
          ) : null}
        </filter>

        {/* Scroll-through capsule refraction + chromatic aberration (R:42, G:32, B:22) */}
        <PrismaticCapsuleFilter
          id="liquid-glass-bar-refract"
          mapUrl={maps.bar}
          scales={[42, 32, 22]}
        />

        {/* Lifted droplet lens strong magnification rim dispersion (R:55, G:42, B:29) */}
        <PrismaticCapsuleFilter
          id="liquid-glass-lens-refract"
          mapUrl={maps.lens}
          scales={[55, 42, 29]}
        />
      </defs>
    </svg>
  );
}

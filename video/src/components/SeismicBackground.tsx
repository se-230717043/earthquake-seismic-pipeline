import React from 'react';
import { AbsoluteFill, useCurrentFrame } from 'remotion';
import { SCENES, TOTAL_FRAMES, theme } from '../theme';

export const SeismicBackground: React.FC = () => {
  const frame = useCurrentFrame();
  const progress = Math.min(1, Math.max(0, frame / (TOTAL_FRAMES - 1)));
  const activeScene =
    SCENES.find((s) => frame >= s.from && frame < s.from + s.duration) ?? SCENES[SCENES.length - 1];

  const driftX = Math.sin(frame / 90) * 28;
  const driftY = Math.cos(frame / 110) * 18;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: theme.bg,
        fontFamily: theme.sans,
        color: theme.text,
        overflow: 'hidden',
      }}
    >
      {/* Ambient radial glows */}
      <div
        style={{
          position: 'absolute',
          top: -260 + driftY,
          left: -180 + driftX,
          width: 980,
          height: 980,
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(34,211,238,0.14) 0%, rgba(34,211,238,0) 68%)',
          filter: 'blur(20px)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          bottom: -280 - driftY,
          right: -180 - driftX,
          width: 920,
          height: 920,
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(249,115,22,0.13) 0%, rgba(249,115,22,0) 68%)',
          filter: 'blur(20px)',
        }}
      />

      {/* Subtle grid + topographic contour lines */}
      <svg
        width="1920"
        height="1080"
        viewBox="0 0 1920 1080"
        style={{ position: 'absolute', inset: 0, opacity: 0.42 }}
      >
        <defs>
          <pattern id="seismic-grid" width="80" height="80" patternUnits="userSpaceOnUse">
            <path
              d="M 80 0 L 0 0 0 80"
              fill="none"
              stroke="rgba(148,163,184,0.08)"
              strokeWidth="1"
            />
          </pattern>
        </defs>
        <rect width="1920" height="1080" fill="url(#seismic-grid)" />
        <g fill="none" stroke="rgba(34,211,238,0.07)" strokeWidth="1.5">
          <ellipse cx="1540" cy="240" rx="220" ry="120" transform="rotate(-12 1540 240)" />
          <ellipse cx="1540" cy="240" rx="340" ry="190" transform="rotate(-12 1540 240)" />
          <ellipse cx="1540" cy="240" rx="470" ry="270" transform="rotate(-12 1540 240)" />
        </g>
        <g fill="none" stroke="rgba(249,115,22,0.06)" strokeWidth="1.5">
          <ellipse cx="280" cy="860" rx="210" ry="110" transform="rotate(14 280 860)" />
          <ellipse cx="280" cy="860" rx="330" ry="180" transform="rotate(14 280 860)" />
        </g>
      </svg>

      {/* Top status bar */}
      <div
        style={{
          position: 'absolute',
          top: 32,
          left: 64,
          right: 64,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: `1px solid ${theme.border}`,
          paddingBottom: 16,
          zIndex: 20,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          <div
            style={{
              width: 10,
              height: 10,
              borderRadius: '50%',
              backgroundColor: theme.emerald,
              boxShadow: `0 0 12px ${theme.emerald}`,
            }}
          />
          <span
            style={{
              fontFamily: theme.mono,
              fontSize: 16,
              letterSpacing: 2.2,
              color: theme.text,
              fontWeight: 600,
            }}
          >
            EARTHQUAKE &amp; SEISMIC PIPELINE // M1–M6
          </span>
        </div>
        <div
          style={{
            fontFamily: theme.mono,
            fontSize: 15,
            letterSpacing: 1.5,
            color: theme.cyan,
          }}
        >
          {activeScene.label}
        </div>
      </div>

      {/* Bottom progress bar */}
      <div
        style={{
          position: 'absolute',
          bottom: 28,
          left: 64,
          right: 64,
          zIndex: 20,
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: 10,
            fontSize: 15,
            color: theme.muted,
          }}
        >
          <span style={{ fontFamily: theme.mono }}>
            USGS M2.5+ · Open-Meteo Elevation · SQLite STRICT Star Schema
          </span>
          <span style={{ fontFamily: theme.mono, color: theme.text }}>
            {Math.round(progress * 100)}% · {activeScene.label}
          </span>
        </div>
        <div
          style={{
            height: 4,
            width: '100%',
            backgroundColor: 'rgba(148,163,184,0.18)',
            borderRadius: 999,
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              height: '100%',
              width: `${progress * 100}%`,
              borderRadius: 999,
              background: `linear-gradient(90deg, ${theme.cyan}, ${theme.emerald}, ${theme.amber})`,
              boxShadow: `0 0 12px ${theme.cyan}`,
            }}
          />
        </div>
      </div>
    </AbsoluteFill>
  );
};

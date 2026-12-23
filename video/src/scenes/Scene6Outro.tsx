import React from 'react';
import { interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { SceneFrame } from '../components/SceneFrame';
import { theme } from '../theme';

const MILESTONES = ['M1', 'M2', 'M3', 'M4', 'M5', 'M6'];
const COMMANDS = [
  'python src/run_pipeline.py --skip-ingest',
  'python src/measure.py',
  'python src/monitor.py',
];

export const Scene6Outro: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const titleIn = spring({ frame: frame - 6, fps, config: { damping: 16 } });
  const termIn = spring({ frame: frame - 26, fps, config: { damping: 16 } });
  const waveProgress = interpolate(frame, [10, 90], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneFrame durationInFrames={180}>
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          textAlign: 'center',
          gap: 30,
          width: '100%',
        }}
      >
        {/* Milestone pills */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
          {MILESTONES.map((m, i) => {
            const anim = spring({ frame: frame - (4 + i * 6), fps, config: { damping: 14 } });
            return (
              <React.Fragment key={m}>
                <div
                  style={{
                    opacity: anim,
                    transform: `scale(${0.8 + anim * 0.2})`,
                    padding: '10px 22px',
                    borderRadius: 999,
                    backgroundColor: 'rgba(16,185,129,0.16)',
                    border: `1.5px solid ${theme.emerald}`,
                    fontFamily: theme.mono,
                    fontSize: 19,
                    fontWeight: 700,
                    color: theme.emerald,
                    boxShadow: `0 0 18px ${theme.emerald}33`,
                  }}
                >
                  ✓ {m}
                </div>
                {i < MILESTONES.length - 1 && (
                  <span style={{ color: theme.dim, fontSize: 20 }}>→</span>
                )}
              </React.Fragment>
            );
          })}
        </div>

        {/* Title */}
        <div style={{ opacity: titleIn, transform: `translateY(${(1 - titleIn) * 18}px)` }}>
          <h2 style={{ margin: 0, fontSize: 64, fontWeight: 800, letterSpacing: -1.4 }}>
            Earthquake &amp; Seismic Activity
            <br />
            <span
              style={{
                background: `linear-gradient(90deg, ${theme.cyan}, ${theme.emerald}, ${theme.amber})`,
                WebkitBackgroundClip: 'text',
                WebkitTextFillColor: 'transparent',
              }}
            >
              Tracking Pipeline
            </span>
          </h2>
          <p style={{ fontSize: 24, color: theme.muted, marginTop: 16 }}>
            Ham veriden doğrulanmış Star Schema’ya — tamamen deterministik ve yeniden üretilebilir.
          </p>
        </div>

        {/* Terminal card */}
        <div
          style={{
            opacity: termIn,
            transform: `translateY(${(1 - termIn) * 20}px)`,
            width: 980,
            textAlign: 'left',
            backgroundColor: '#0B1220',
            border: `1px solid ${theme.borderStrong}`,
            borderRadius: 18,
            overflow: 'hidden',
            boxShadow: '0 28px 70px rgba(0,0,0,0.55)',
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(30,41,59,0.75)',
              padding: '12px 20px',
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              borderBottom: `1px solid ${theme.border}`,
            }}
          >
            <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#EF4444' }} />
            <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#F59E0B' }} />
            <div style={{ width: 12, height: 12, borderRadius: '50%', backgroundColor: '#10B981' }} />
            <span style={{ fontFamily: theme.mono, fontSize: 15, color: theme.muted, marginLeft: 10 }}>
              yeniden-uretim.sh
            </span>
          </div>
          <div
            style={{
              padding: '26px 32px',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
              fontFamily: theme.mono,
              fontSize: 24,
            }}
          >
            {COMMANDS.map((cmd) => (
              <div key={cmd} style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
                <span style={{ color: theme.emerald, fontWeight: 700 }}>$</span>
                <span style={{ color: theme.text }}>{cmd}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Closing wave */}
        <svg width="980" height="56" viewBox="0 0 980 56">
          <defs>
            <clipPath id="outro-wave-clip">
              <rect x="0" y="0" width={980 * waveProgress} height="56" />
            </clipPath>
          </defs>
          <g clipPath="url(#outro-wave-clip)">
            <polyline
              points="0,28 180,28 240,22 270,42 300,8 330,48 360,16 390,34 420,28 600,28 630,20 660,38 690,14 720,40 750,28 980,28"
              fill="none"
              stroke={theme.cyan}
              strokeWidth="3"
              strokeLinecap="round"
              strokeLinejoin="round"
              opacity="0.7"
            />
          </g>
        </svg>
      </div>
    </SceneFrame>
  );
};

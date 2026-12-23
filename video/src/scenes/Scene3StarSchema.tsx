import React from 'react';
import { interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { SceneFrame } from '../components/SceneFrame';
import { theme } from '../theme';

const GUARANTEES = [
  {
    title: 'Tek Transaction & Rollback',
    desc: 'Hata anında önceki serving sürümü eksiksiz korunur.',
    accent: theme.amber,
  },
  {
    title: 'SHA-256 Deterministik İnşa',
    desc: 'Her yeniden üretim aynı özeti (~15 ms) verir.',
    accent: theme.cyan,
  },
  {
    title: 'Q1–Q3 Core = Serving',
    desc: 'Tüm analitik sorgularda %100 birebir sonuç eşitliği.',
    accent: theme.emerald,
  },
];

export const Scene3StarSchema: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const headerIn = spring({ frame: frame - 4, fps, config: { damping: 16 } });
  const centerIn = spring({ frame: frame - 14, fps, config: { damping: 16 } });
  const sideIn = spring({ frame: frame - 26, fps, config: { damping: 16 } });
  const lineDraw = interpolate(frame, [28, 65], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <SceneFrame durationInFrames={300}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 34, width: '100%' }}>
        {/* Header */}
        <div style={{ opacity: headerIn, transform: `translateY(${(1 - headerIn) * 18}px)` }}>
          <div style={{ fontFamily: theme.mono, fontSize: 16, color: theme.amber, letterSpacing: 1.8 }}>
            M6 SERVING KATMANI // build_serving.py
          </div>
          <h2 style={{ margin: '8px 0 0 0', fontSize: 52, fontWeight: 800, letterSpacing: -1 }}>
            Star Schema (Yıldız Şema) Mimarisi
          </h2>
        </div>

        {/* 3-column ER Diagram */}
        <div
          style={{
            position: 'relative',
            display: 'grid',
            gridTemplateColumns: '1fr 1.25fr 1fr',
            gap: 56,
            alignItems: 'center',
            padding: '12px 0',
          }}
        >
          {/* SVG Connectors */}
          <svg
            width="100%"
            height="100%"
            viewBox="0 0 1792 340"
            style={{ position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: 0 }}
          >
            <line
              x1="470"
              y1="170"
              x2={470 + 135 * lineDraw}
              y2="170"
              stroke={theme.cyan}
              strokeWidth="4"
              strokeDasharray="10 8"
            />
            <line
              x1="1322"
              y1="170"
              x2={1322 - 135 * lineDraw}
              y2="170"
              stroke={theme.emerald}
              strokeWidth="4"
              strokeDasharray="10 8"
            />
          </svg>

          {/* Left: dim_location */}
          <div
            style={{
              zIndex: 1,
              opacity: sideIn,
              transform: `translateX(${(1 - sideIn) * -24}px)`,
              backgroundColor: theme.surface,
              border: `1.5px solid ${theme.cyan}66`,
              borderRadius: 18,
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                backgroundColor: `${theme.cyan}1F`,
                padding: '16px 24px',
                borderBottom: `1px solid ${theme.cyan}44`,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span style={{ fontFamily: theme.mono, fontSize: 22, fontWeight: 700, color: theme.cyan }}>
                dim_location
              </span>
              <span style={{ fontFamily: theme.mono, fontSize: 14, color: theme.muted }}>BOYUT</span>
            </div>
            <div style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: 14, fontSize: 21 }}>
              <div style={{ fontWeight: 700, color: theme.text }}>1.884 benzersiz koordinat</div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>• location_key (PK)</div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>• elevation_band</div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>• 10° mekansal hücre</div>
            </div>
          </div>

          {/* Center: fact_earthquake_event */}
          <div
            style={{
              zIndex: 1,
              opacity: centerIn,
              transform: `scale(${0.94 + centerIn * 0.06})`,
              backgroundColor: '#121E35',
              border: `2px solid ${theme.amber}`,
              borderRadius: 20,
              overflow: 'hidden',
              boxShadow: `0 0 42px ${theme.amber}28`,
            }}
          >
            <div
              style={{
                backgroundColor: `${theme.amber}22`,
                padding: '18px 26px',
                borderBottom: `1px solid ${theme.amber}55`,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span style={{ fontFamily: theme.mono, fontSize: 24, fontWeight: 700, color: theme.amber }}>
                fact_earthquake_event
              </span>
              <span
                style={{
                  fontFamily: theme.mono,
                  fontSize: 14,
                  color: theme.text,
                  backgroundColor: `${theme.amber}44`,
                  padding: '4px 10px',
                  borderRadius: 6,
                }}
              >
                FACT
              </span>
            </div>
            <div style={{ padding: '24px 26px', display: 'flex', flexDirection: 'column', gap: 14, fontSize: 21 }}>
              <div style={{ fontSize: 26, fontWeight: 800, color: theme.text }}>
                1.883 temiz USGS depremi
              </div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.cyan }}>
                • date_key (FK) · location_key (FK)
              </div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>
                • event_count · magnitude_sum · magnitude_count
              </div>
              <div
                style={{
                  marginTop: 6,
                  padding: '10px 14px',
                  borderRadius: 10,
                  backgroundColor: 'rgba(15,23,42,0.85)',
                  border: `1px solid ${theme.border}`,
                  fontSize: 17,
                  color: theme.text,
                }}
              >
                <strong>Tane:</strong> Her kullanılabilir temiz USGS depremi için 1 satır.
              </div>
            </div>
          </div>

          {/* Right: dim_date */}
          <div
            style={{
              zIndex: 1,
              opacity: sideIn,
              transform: `translateX(${(1 - sideIn) * 24}px)`,
              backgroundColor: theme.surface,
              border: `1.5px solid ${theme.emerald}66`,
              borderRadius: 18,
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                backgroundColor: `${theme.emerald}1F`,
                padding: '16px 24px',
                borderBottom: `1px solid ${theme.emerald}44`,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span style={{ fontFamily: theme.mono, fontSize: 22, fontWeight: 700, color: theme.emerald }}>
                dim_date
              </span>
              <span style={{ fontFamily: theme.mono, fontSize: 14, color: theme.muted }}>BOYUT</span>
            </div>
            <div style={{ padding: '22px 24px', display: 'flex', flexDirection: 'column', gap: 14, fontSize: 21 }}>
              <div style={{ fontWeight: 700, color: theme.text }}>39 kesintisiz UTC günü</div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>• date_key (PK)</div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>• partial_edge (2 gün)</div>
              <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.muted }}>• unknown (37 gün)</div>
            </div>
          </div>
        </div>

        {/* Bottom 3 guarantee cards */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 22 }}>
          {GUARANTEES.map((g, i) => {
            const anim = spring({ frame: frame - (55 + i * 10), fps, config: { damping: 16 } });
            return (
              <div
                key={g.title}
                style={{
                  opacity: anim,
                  transform: `translateY(${(1 - anim) * 18}px)`,
                  backgroundColor: 'rgba(15,23,42,0.9)',
                  border: `1px solid ${theme.border}`,
                  borderLeft: `4px solid ${g.accent}`,
                  borderRadius: 14,
                  padding: '20px 24px',
                }}
              >
                <div style={{ fontSize: 22, fontWeight: 700, color: g.accent }}>{g.title}</div>
                <div style={{ fontSize: 18, color: theme.muted, marginTop: 6, lineHeight: 1.35 }}>
                  {g.desc}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </SceneFrame>
  );
};

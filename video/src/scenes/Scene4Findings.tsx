import React from 'react';
import { Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';
import { SceneFrame } from '../components/SceneFrame';
import { theme } from '../theme';

const BANDS = [
  { label: 'Deniz Seviyesi ve Altı', meta: 'n = 1.010', mean: 3.991, max: 4.5, color: theme.cyan },
  { label: 'Yüksek Kesimler (>500m)', meta: 'n = 302', mean: 3.793, max: 4.5, color: theme.amber },
  { label: 'Alçak Kesimler (0–500m)', meta: 'n = 188', mean: 3.482, max: 4.5, color: theme.emerald },
];

export const Scene4Findings: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const headerIn = spring({ frame: frame - 4, fps, config: { damping: 16 } });
  const chartIn = spring({ frame: frame - 28, fps, config: { damping: 16 } });

  return (
    <SceneFrame durationInFrames={330}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 26, width: '100%' }}>
        {/* Header */}
        <div style={{ opacity: headerIn, transform: `translateY(${(1 - headerIn) * 18}px)` }}>
          <div style={{ fontFamily: theme.mono, fontSize: 16, color: theme.emerald, letterSpacing: 1.8 }}>
            M4 KEŞİFSEL VERİ ANALİZİ // 2026-10-22 .. 2026-11-15 UTC
          </div>
          <h2 style={{ margin: '8px 0 0 0', fontSize: 52, fontWeight: 800, letterSpacing: -1 }}>
            EDA Bulguları: Büyüklük &amp; Rakım İlişkisi
          </h2>
        </div>

        {/* 3 KPI cards */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 22 }}>
          {[
            {
              value: '1.500',
              label: 'Analiz Edilen Deprem',
              sub: 'M2.5–7.0 · %100 veri kapsamı',
              color: theme.cyan,
              delay: 12,
            },
            {
              value: '3.887',
              label: 'Ortalama Büyüklük',
              sub: 'Ham = Temiz (fark: 0.0000)',
              color: theme.emerald,
              delay: 20,
            },
            {
              value: '-0.396',
              label: 'Yayla − Deniz Seviyesi',
              sub: '%95 Bootstrap GA: -0.629 .. -0.167',
              color: theme.amber,
              delay: 28,
            },
          ].map((kpi) => {
            const anim = spring({ frame: frame - kpi.delay, fps, config: { damping: 15 } });
            return (
              <div
                key={kpi.label}
                style={{
                  opacity: anim,
                  transform: `translateY(${(1 - anim) * 18}px)`,
                  backgroundColor: 'rgba(15,23,42,0.9)',
                  border: `1px solid ${theme.border}`,
                  borderTop: `4px solid ${kpi.color}`,
                  borderRadius: 16,
                  padding: '20px 26px',
                }}
              >
                <div style={{ fontFamily: theme.mono, fontSize: 48, fontWeight: 800, color: kpi.color }}>
                  {kpi.value}
                </div>
                <div style={{ fontSize: 22, fontWeight: 700, marginTop: 4 }}>{kpi.label}</div>
                <div style={{ fontSize: 17, color: theme.muted, marginTop: 4 }}>{kpi.sub}</div>
              </div>
            );
          })}
        </div>

        {/* Bottom split: Bar chart + real PNG */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.08fr', gap: 26, alignItems: 'stretch' }}>
          {/* Left: Animated horizontal bars */}
          <div
            style={{
              backgroundColor: 'rgba(15,23,42,0.9)',
              border: `1px solid ${theme.border}`,
              borderRadius: 18,
              padding: '28px 30px',
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'space-between',
              gap: 20,
            }}
          >
            <div>
              <div style={{ fontSize: 24, fontWeight: 700, color: theme.text }}>
                Rakım Grubuna Göre Ortalama Büyüklük
              </div>
              <div style={{ fontSize: 17, color: theme.muted, marginTop: 4 }}>
                Sabit yükseklik bantları (olay ağırlıklı)
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
              {BANDS.map((band, i) => {
                const grow = interpolate(frame, [38 + i * 14, 92 + i * 14], [0, 1], {
                  extrapolateLeft: 'clamp',
                  extrapolateRight: 'clamp',
                });
                const pct = ((band.mean - 2.5) / (band.max - 2.5)) * 100 * grow;
                return (
                  <div key={band.label} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                      <span style={{ fontSize: 20, fontWeight: 600, color: theme.text }}>
                        {band.label}{' '}
                        <span style={{ color: theme.muted, fontSize: 16 }}>({band.meta})</span>
                      </span>
                      <span style={{ fontFamily: theme.mono, fontSize: 24, fontWeight: 700, color: band.color }}>
                        {band.mean.toFixed(3)}
                      </span>
                    </div>
                    <div
                      style={{
                        height: 24,
                        width: '100%',
                        backgroundColor: 'rgba(148,163,184,0.14)',
                        borderRadius: 999,
                        overflow: 'hidden',
                      }}
                    >
                      <div
                        style={{
                          height: '100%',
                          width: `${Math.max(4, pct)}%`,
                          backgroundColor: band.color,
                          borderRadius: 999,
                          boxShadow: `0 0 16px ${band.color}55`,
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <div
              style={{
                padding: '14px 18px',
                borderRadius: 12,
                backgroundColor: 'rgba(249,115,22,0.1)',
                border: `1px solid ${theme.amber}44`,
                fontSize: 17,
                color: theme.text,
                lineHeight: 1.4,
              }}
            >
              <strong>Önemli Not:</strong> Genel korelasyon zayıf ve keşifseldir{' '}
              <span style={{ fontFamily: theme.mono, color: theme.amber }}>
                (r = 0.076, ρ = -0.127)
              </span>
              ; yüzey rakımı odak derinliği değildir.
            </div>
          </div>

          {/* Right: Real figure from project */}
          <div
            style={{
              opacity: chartIn,
              transform: `scale(${0.96 + chartIn * 0.04})`,
              backgroundColor: 'rgba(15,23,42,0.92)',
              border: `1px solid ${theme.borderStrong}`,
              borderRadius: 18,
              padding: '18px 20px',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <div
              style={{
                width: '100%',
                backgroundColor: '#FFFFFF',
                borderRadius: 12,
                padding: 8,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <Img
                src={staticFile('figures/elevation_group_comparison.png')}
                style={{ width: '100%', maxHeight: 365, objectFit: 'contain' }}
              />
            </div>
            <div style={{ fontFamily: theme.mono, fontSize: 16, color: theme.cyan }}>
              M4 Gerçek Analiz Grafiği · 20.000 Mekansal Hücre Bootstrap
            </div>
          </div>
        </div>
      </div>
    </SceneFrame>
  );
};

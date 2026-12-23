import React from 'react';
import { interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { SceneFrame } from '../components/SceneFrame';
import { theme } from '../theme';

const DRILLS = [
  { name: 'API & Adım Hatası', detail: 'Anında durdurma (exit 1)', badge: 'STOP', color: theme.red },
  { name: 'Transaction Rollback', detail: 'Eski serving SHA-256 korunur', badge: 'PASS', color: theme.emerald },
  { name: 'Çakışan Çalıştırma', detail: 'pipeline.lock engeller (exit 75)', badge: 'STOP', color: theme.amber },
  { name: 'Eski Snapshot Yükleme', detail: 'Guarded upsert yeni veriyi korur', badge: 'PASS', color: theme.emerald },
  { name: 'Dış İzleme (monitor.py)', detail: 'Kaçırılan saatlik slot alarmı', badge: 'PASS', color: theme.cyan },
];

const BENCHMARKS = [
  { label: 'Q1 · Rakım Bant Özeti', current: '0.57 ms', scaleMs: 87, max: 160, color: theme.cyan },
  { label: 'Q2 · Günlük UTC Sayım (index)', current: '1.10 ms', scaleMs: 91, max: 160, color: theme.emerald },
  { label: 'Q3 · Hücre Ağırlıklı Fark', current: '0.97 ms', scaleMs: 134, max: 160, color: theme.amber },
];

export const Scene5Reliability: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const headerIn = spring({ frame: frame - 4, fps, config: { damping: 16 } });

  return (
    <SceneFrame durationInFrames={270}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 28, width: '100%' }}>
        {/* Header */}
        <div style={{ opacity: headerIn, transform: `translateY(${(1 - headerIn) * 18}px)` }}>
          <div style={{ fontFamily: theme.mono, fontSize: 16, color: theme.cyan, letterSpacing: 1.8 }}>
            OPERASYON &amp; ÖLÇEK // measure.py · drill_serving_validation.py
          </div>
          <h2 style={{ margin: '8px 0 0 0', fontSize: 52, fontWeight: 800, letterSpacing: -1 }}>
            Güvenilirlik, Hata Tatbikatları &amp; 100x Ölçek
          </h2>
        </div>

        {/* Two-column layout */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 28 }}>
          {/* Left: Drills */}
          <div
            style={{
              backgroundColor: 'rgba(15,23,42,0.9)',
              border: `1px solid ${theme.border}`,
              borderRadius: 18,
              padding: '28px 30px',
              display: 'flex',
              flexDirection: 'column',
              gap: 16,
            }}
          >
            <div style={{ fontSize: 25, fontWeight: 700, color: theme.text, marginBottom: 4 }}>
              Doğrulama &amp; Hata Tatbikatları
            </div>
            {DRILLS.map((drill, i) => {
              const anim = spring({ frame: frame - (16 + i * 10), fps, config: { damping: 15 } });
              return (
                <div
                  key={drill.name}
                  style={{
                    opacity: anim,
                    transform: `translateX(${(1 - anim) * -18}px)`,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    backgroundColor: theme.surfaceAlt,
                    border: `1px solid ${theme.border}`,
                    borderRadius: 12,
                    padding: '15px 20px',
                  }}
                >
                  <div>
                    <div style={{ fontSize: 20, fontWeight: 700, color: theme.text }}>{drill.name}</div>
                    <div style={{ fontSize: 16, color: theme.muted, marginTop: 2 }}>{drill.detail}</div>
                  </div>
                  <div
                    style={{
                      fontFamily: theme.mono,
                      fontSize: 15,
                      fontWeight: 700,
                      color: drill.color,
                      backgroundColor: `${drill.color}1F`,
                      border: `1px solid ${drill.color}55`,
                      padding: '5px 12px',
                      borderRadius: 8,
                    }}
                  >
                    {drill.badge}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Right: 100x Benchmark */}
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
              <div style={{ fontSize: 25, fontWeight: 700, color: theme.text }}>
                Performans &amp; 100x Sentetik Ölçek
              </div>
              <div style={{ fontFamily: theme.mono, fontSize: 16, color: theme.muted, marginTop: 6 }}>
                Mevcut DB: 1.72 MB (1.883 satır) → 100x: 22.5 MB (188.300 satır)
              </div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 26 }}>
              {BENCHMARKS.map((b, i) => {
                const grow = interpolate(frame, [30 + i * 14, 86 + i * 14], [0, 1], {
                  extrapolateLeft: 'clamp',
                  extrapolateRight: 'clamp',
                });
                const widthPct = (b.scaleMs / b.max) * 100 * grow;
                return (
                  <div key={b.label} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
                      <span style={{ fontSize: 20, fontWeight: 600, color: theme.text }}>{b.label}</span>
                      <span style={{ fontFamily: theme.mono, fontSize: 17, color: theme.muted }}>
                        Mevcut:{' '}
                        <strong style={{ color: theme.emerald }}>{b.current}</strong>
                        {'  |  '}100x:{' '}
                        <strong style={{ color: b.color }}>{b.scaleMs} ms</strong>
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
                          width: `${Math.max(4, widthPct)}%`,
                          backgroundColor: b.color,
                          borderRadius: 999,
                          boxShadow: `0 0 14px ${b.color}55`,
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                backgroundColor: 'rgba(16,185,129,0.12)',
                border: `1px solid ${theme.emerald}55`,
                borderRadius: 12,
                padding: '16px 20px',
                fontFamily: theme.mono,
                fontSize: 18,
                color: theme.emerald,
                fontWeight: 600,
              }}
            >
              <span>✓ Salt-Okunur Ölçüm Kanıtı</span>
              <span>database_unchanged = True</span>
            </div>
          </div>
        </div>
      </div>
    </SceneFrame>
  );
};

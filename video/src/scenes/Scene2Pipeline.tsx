import React from 'react';
import { spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { SceneFrame } from '../components/SceneFrame';
import { theme } from '../theme';

const STEPS = [
  { num: '01', file: 'ingest.py', title: 'Artımlı Çekim', desc: '168s kurtarma penceresi, 2s overlap', color: theme.cyan },
  { num: '02', file: 'load.py', title: 'SQLite STRICT', desc: 'Ham JSON & guarded upsert', color: theme.cyan },
  { num: '03', file: 'clean.py', title: 'Deterministik Temizleme', desc: 'Tekilleştirme & kalite flag’leri', color: theme.emerald },
  { num: '04', file: 'build_serving.py', title: 'Star Schema', desc: 'Tek transaction atomik inşa', color: theme.amber },
  { num: '05', file: 'validate_serving.py', title: '8 Serving Kontrolü', desc: 'Mutabakat & Q1–Q3 eşitlik', color: theme.amber },
  { num: '06', file: 'validate.py', title: 'Kalite & Tazelik', desc: 'Hacim ve run-time doğrulama', color: theme.emerald },
];

export const Scene2Pipeline: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const headerIn = spring({ frame: frame - 4, fps, config: { damping: 16 } });
  const activeIndex = Math.floor((Math.max(0, frame - 40) / 36) % STEPS.length);

  return (
    <SceneFrame durationInFrames={300}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 30, width: '100%' }}>
        {/* Header */}
        <div
          style={{
            opacity: headerIn,
            transform: `translateY(${(1 - headerIn) * 18}px)`,
          }}
        >
          <div style={{ fontFamily: theme.mono, fontSize: 16, color: theme.cyan, letterSpacing: 1.8 }}>
            MİMARİ &amp; OTOMASYON // run_pipeline.py
          </div>
          <h2 style={{ margin: '8px 0 0 0', fontSize: 52, fontWeight: 800, letterSpacing: -1 }}>
            Veri Kaynakları &amp; 6 Adımlı Otomatik Pipeline
          </h2>
        </div>

        {/* Data source cards */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 24 }}>
          {[
            {
              tag: 'BİRİNCİL KAYNAK',
              title: 'USGS Earthquake API',
              desc: 'Küresel M2.5+ GeoJSON deprem akışı · Son 1.500 olay & 2 saatlik overlap penceresi',
              accent: theme.amber,
              delay: 14,
            },
            {
              tag: 'İKİNCİL KAYNAK',
              title: 'Open-Meteo Elevation API',
              desc: 'Her benzersiz deprem koordinatı için 100’lü batch hâlinde eşzamanlı yüzey rakımı',
              accent: theme.cyan,
              delay: 22,
            },
          ].map((src) => {
            const anim = spring({ frame: frame - src.delay, fps, config: { damping: 16 } });
            return (
              <div
                key={src.title}
                style={{
                  opacity: anim,
                  transform: `translateY(${(1 - anim) * 16}px)`,
                  backgroundColor: 'rgba(15,23,42,0.9)',
                  border: `1px solid ${theme.border}`,
                  borderTop: `4px solid ${src.accent}`,
                  borderRadius: 16,
                  padding: '22px 28px',
                }}
              >
                <div style={{ fontFamily: theme.mono, fontSize: 14, color: src.accent, letterSpacing: 1.5 }}>
                  {src.tag}
                </div>
                <div style={{ fontSize: 30, fontWeight: 700, marginTop: 6 }}>{src.title}</div>
                <div style={{ fontSize: 20, color: theme.muted, marginTop: 6, lineHeight: 1.35 }}>
                  {src.desc}
                </div>
              </div>
            );
          })}
        </div>

        {/* 6-step pipeline flow */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(6, 1fr)',
            gap: 16,
            marginTop: 6,
          }}
        >
          {STEPS.map((step, i) => {
            const anim = spring({
              frame: frame - (30 + i * 10),
              fps,
              config: { damping: 15 },
            });
            const isActive = frame >= 45 && i === activeIndex;
            return (
              <div
                key={step.file}
                style={{
                  position: 'relative',
                  opacity: anim,
                  transform: `translateY(${(1 - anim) * 20}px) scale(${isActive ? 1.03 : 1})`,
                  backgroundColor: isActive ? '#17233B' : theme.surface,
                  border: `1.5px solid ${isActive ? step.color : theme.border}`,
                  borderRadius: 16,
                  padding: '22px 18px',
                  boxShadow: isActive ? `0 0 28px ${step.color}33` : 'none',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
                  minHeight: 215,
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span
                    style={{
                      fontFamily: theme.mono,
                      fontSize: 15,
                      color: step.color,
                      fontWeight: 700,
                      padding: '4px 10px',
                      borderRadius: 8,
                      backgroundColor: `${step.color}1F`,
                    }}
                  >
                    {step.num}
                  </span>
                  {i < STEPS.length - 1 && (
                    <span style={{ color: theme.dim, fontSize: 22, fontWeight: 700 }}>→</span>
                  )}
                </div>
                <div style={{ fontFamily: theme.mono, fontSize: 18, color: theme.text, fontWeight: 700 }}>
                  {step.file}
                </div>
                <div style={{ fontSize: 21, fontWeight: 700, color: theme.text, lineHeight: 1.2 }}>
                  {step.title}
                </div>
                <div style={{ fontSize: 17, color: theme.muted, lineHeight: 1.35 }}>
                  {step.desc}
                </div>
              </div>
            );
          })}
        </div>

        {/* Bottom ops strip */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            backgroundColor: 'rgba(15,23,42,0.85)',
            border: `1px solid ${theme.border}`,
            borderRadius: 14,
            padding: '18px 28px',
            marginTop: 6,
            fontFamily: theme.mono,
            fontSize: 18,
            color: theme.text,
          }}
        >
          <span>⏱ Timeout Koruması (exit 124)</span>
          <span style={{ color: theme.dim }}>·</span>
          <span>🔒 Lock Dosyası (exit 75)</span>
          <span style={{ color: theme.dim }}>·</span>
          <span>🕒 Saatlik Windows Task Scheduler</span>
          <span style={{ color: theme.dim }}>·</span>
          <span>🩺 Dış Sağlık İzleme (monitor.py)</span>
        </div>
      </div>
    </SceneFrame>
  );
};

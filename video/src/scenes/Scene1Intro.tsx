import React from 'react';
import { interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { SceneFrame } from '../components/SceneFrame';
import { theme } from '../theme';

const SEISMO_POINTS =
  '0,80 90,80 140,78 180,84 220,76 260,80 310,80 345,62 375,112 405,22 435,142 465,12 495,128 525,52 555,96 585,74 620,80 710,80 760,79 810,82 860,78 910,80 990,80 1020,66 1050,104 1080,38 1110,124 1140,68 1170,88 1200,80 1320,80 1440,80';

const STACK = [
  'Python',
  'SQLite STRICT',
  'USGS API',
  'Open-Meteo',
  'Star Schema',
  'Task Scheduler',
];

export const Scene1Intro: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const waveProgress = interpolate(frame, [8, 75], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const badgeIn = spring({ frame: frame - 10, fps, config: { damping: 16 } });
  const titleIn = spring({ frame: frame - 18, fps, config: { damping: 16 } });
  const cardIn = spring({ frame: frame - 36, fps, config: { damping: 16 } });

  return (
    <SceneFrame durationInFrames={240}>
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-start',
          gap: 28,
          maxWidth: 1620,
          margin: '0 auto',
          width: '100%',
        }}
      >
        {/* Seismograph SVG waveform */}
        <svg
          width="100%"
          height="140"
          viewBox="0 0 1440 160"
          style={{ overflow: 'visible', marginBottom: 4 }}
        >
          <defs>
            <linearGradient id="seismo-grad" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor={theme.cyan} stopOpacity="0.2" />
              <stop offset="35%" stopColor={theme.cyan} />
              <stop offset="68%" stopColor={theme.amber} />
              <stop offset="100%" stopColor={theme.emerald} />
            </linearGradient>
            <clipPath id="wave-clip">
              <rect x="0" y="0" width={1440 * waveProgress} height="160" />
            </clipPath>
          </defs>
          <line x1="0" y1="80" x2="1440" y2="80" stroke="rgba(148,163,184,0.16)" strokeWidth="1" />
          <g clipPath="url(#wave-clip)">
            <polyline
              points={SEISMO_POINTS}
              fill="none"
              stroke="url(#seismo-grad)"
              strokeWidth="4.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              style={{ filter: 'drop-shadow(0 0 10px rgba(34,211,238,0.55))' }}
            />
          </g>
        </svg>

        {/* Badge */}
        <div
          style={{
            opacity: badgeIn,
            transform: `translateY(${(1 - badgeIn) * 16}px)`,
            display: 'inline-flex',
            alignItems: 'center',
            gap: 10,
            padding: '10px 20px',
            borderRadius: 999,
            backgroundColor: 'rgba(34,211,238,0.12)',
            border: `1px solid ${theme.borderStrong}`,
            color: theme.cyan,
            fontFamily: theme.mono,
            fontSize: 18,
            fontWeight: 600,
            letterSpacing: 1.4,
          }}
        >
          UÇTAN UCA VERİ MÜHENDİSLİĞİ &amp; SİSMİK ANALİZ (M1–M6)
        </div>

        {/* Title */}
        <h1
          style={{
            margin: 0,
            fontSize: 78,
            lineHeight: 1.06,
            fontWeight: 800,
            letterSpacing: -1.5,
            opacity: titleIn,
            transform: `translateY(${(1 - titleIn) * 20}px)`,
            maxWidth: 1450,
          }}
        >
          Earthquake &amp; Seismic Activity
          <br />
          <span
            style={{
              background: `linear-gradient(90deg, ${theme.cyan}, ${theme.emerald} 55%, ${theme.amber})`,
              WebkitBackgroundClip: 'text',
              WebkitTextFillColor: 'transparent',
            }}
          >
            Tracking Pipeline
          </span>
        </h1>

        {/* Research question card */}
        <div
          style={{
            opacity: cardIn,
            transform: `translateY(${(1 - cardIn) * 18}px)`,
            backgroundColor: 'rgba(15,23,42,0.88)',
            border: `1px solid ${theme.border}`,
            borderLeft: `5px solid ${theme.amber}`,
            borderRadius: 16,
            padding: '26px 34px',
            maxWidth: 1380,
            boxShadow: '0 24px 60px rgba(0,0,0,0.45)',
          }}
        >
          <div
            style={{
              fontFamily: theme.mono,
              fontSize: 16,
              color: theme.amber,
              letterSpacing: 1.6,
              marginBottom: 10,
              fontWeight: 600,
            }}
          >
            ARAŞTIRMA SORUSU
          </div>
          <div style={{ fontSize: 30, lineHeight: 1.4, color: theme.text, fontWeight: 500 }}>
            Deprem büyüklüğü ve sıklığı, yüzey yüksekliği (rakım) ve coğrafyayla nasıl ilişkilidir?
          </div>
        </div>

        {/* Tech stack pills */}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, marginTop: 6 }}>
          {STACK.map((item, i) => {
            const pillIn = spring({
              frame: frame - (54 + i * 7),
              fps,
              config: { damping: 14 },
            });
            return (
              <div
                key={item}
                style={{
                  opacity: pillIn,
                  transform: `translateY(${(1 - pillIn) * 14}px)`,
                  padding: '12px 22px',
                  borderRadius: 12,
                  backgroundColor: theme.surfaceAlt,
                  border: `1px solid ${theme.border}`,
                  fontFamily: theme.mono,
                  fontSize: 19,
                  color: theme.text,
                  fontWeight: 500,
                }}
              >
                {item}
              </div>
            );
          })}
        </div>
      </div>
    </SceneFrame>
  );
};

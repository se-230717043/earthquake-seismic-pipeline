export const theme = {
  bg: '#070B12',
  surface: '#0F172A',
  surfaceAlt: '#131C31',
  border: 'rgba(148, 163, 184, 0.18)',
  borderStrong: 'rgba(34, 211, 238, 0.35)',
  amber: '#F97316',
  red: '#EF4444',
  cyan: '#22D3EE',
  emerald: '#10B981',
  text: '#F8FAFC',
  muted: '#94A3B8',
  dim: '#64748B',
  sans: "'Segoe UI', system-ui, -apple-system, BlinkMacSystemFont, sans-serif",
  mono: "'Cascadia Code', 'Consolas', 'Courier New', monospace",
} as const;

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;
export const TOTAL_FRAMES = 1620;

export const SCENES = [
  { id: 'intro', from: 0, duration: 240, label: '01 · Genel Bakış & Araştırma Sorusu' },
  { id: 'pipeline', from: 240, duration: 300, label: '02 · Veri Kaynakları & 6 Adımlı Pipeline' },
  { id: 'star', from: 540, duration: 300, label: '03 · M6 Serving Katmanı & Star Schema' },
  { id: 'eda', from: 840, duration: 330, label: '04 · M4 Keşifsel Veri Analizi Bulguları' },
  { id: 'reliability', from: 1170, duration: 270, label: '05 · Güvenilirlik & 100x Ölçek Testi' },
  { id: 'outro', from: 1440, duration: 180, label: '06 · Yeniden Üretilebilirlik & Özet' },
] as const;

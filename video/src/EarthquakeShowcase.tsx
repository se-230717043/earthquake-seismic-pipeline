import React from 'react';
import { AbsoluteFill, Sequence } from 'remotion';
import { SeismicBackground } from './components/SeismicBackground';
import { Scene1Intro } from './scenes/Scene1Intro';
import { Scene2Pipeline } from './scenes/Scene2Pipeline';
import { Scene3StarSchema } from './scenes/Scene3StarSchema';
import { Scene4Findings } from './scenes/Scene4Findings';
import { Scene5Reliability } from './scenes/Scene5Reliability';
import { Scene6Outro } from './scenes/Scene6Outro';
import { SCENES, theme } from './theme';

export const EarthquakeShowcase: React.FC = () => {
  const [s1, s2, s3, s4, s5, s6] = SCENES;

  return (
    <AbsoluteFill style={{ color: theme.text, fontFamily: theme.sans, backgroundColor: theme.bg }}>
      <SeismicBackground />
      <Sequence from={s1.from} durationInFrames={s1.duration}>
        <Scene1Intro />
      </Sequence>
      <Sequence from={s2.from} durationInFrames={s2.duration}>
        <Scene2Pipeline />
      </Sequence>
      <Sequence from={s3.from} durationInFrames={s3.duration}>
        <Scene3StarSchema />
      </Sequence>
      <Sequence from={s4.from} durationInFrames={s4.duration}>
        <Scene4Findings />
      </Sequence>
      <Sequence from={s5.from} durationInFrames={s5.duration}>
        <Scene5Reliability />
      </Sequence>
      <Sequence from={s6.from} durationInFrames={s6.duration}>
        <Scene6Outro />
      </Sequence>
    </AbsoluteFill>
  );
};

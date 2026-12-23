import React from 'react';
import { Composition } from 'remotion';
import { EarthquakeShowcase } from './EarthquakeShowcase';
import { FPS, HEIGHT, TOTAL_FRAMES, WIDTH } from './theme';

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="EarthquakeShowcase"
        component={EarthquakeShowcase}
        durationInFrames={TOTAL_FRAMES}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />
    </>
  );
};

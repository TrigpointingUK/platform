import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent } from '@testing-library/react';
import L from 'leaflet';
import '../leafletRemovedMap';

// Leaflet keeps its own reference to requestAnimationFrame when it loads, so
// replace it first. Frames then run only when a test asks for them.
const frames = vi.hoisted(() => {
  const queue: FrameRequestCallback[] = [];
  window.requestAnimationFrame = (callback) => queue.push(callback);
  return queue;
});

const runFrames = () => frames.splice(0).forEach((callback) => callback(0));

describe('leafletRemovedMap', () => {
  let map: L.Map;

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    const container = document.createElement('div');
    document.body.appendChild(container);
    map = L.map(container, { inertia: true }).setView([54, -2], 7);
    frames.length = 0;
  });

  afterEach(() => {
    vi.useRealTimers();
    document.body.replaceChildren();
  });

  // Drags the map and lets go while still moving, so that it should glide on
  const flick = () => {
    fireEvent.mouseDown(map.getContainer(), { which: 1, clientX: 0, clientY: 0 });
    for (const clientX of [20, 40, 60]) {
      vi.advanceTimersByTime(10);
      fireEvent.mouseMove(map.getContainer(), { clientX, clientY: 0 });
    }
    fireEvent.mouseUp(map.getContainer());
  };

  it('still glides after a flick', () => {
    const panBy = vi.spyOn(map, 'panBy');

    flick();
    runFrames();

    expect(panBy).toHaveBeenCalledOnce();
    expect(map.getPane('mapPane')).toHaveClass('leaflet-pan-anim');
    map.remove();
  });

  it('does not throw if the map is removed straight after a flick', () => {
    flick();
    expect(frames).not.toHaveLength(0);
    map.remove();

    expect(runFrames).not.toThrow();
  });
});

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render } from '@testing-library/react';
import L from 'leaflet';
import { HeatLayer } from 'leaflet.heat';
import HeatmapLayer from '../HeatmapLayer';

// Uses the real Leaflet and leaflet.heat rather than mocks, so that a
// leaflet.heat upgrade that changes how the layer is created or attached
// (as 1.0 did by dropping L.heatLayer) fails here instead of only in the browser.

const mapRef = vi.hoisted(() => ({ current: null as L.Map | null }));

vi.mock('react-leaflet', () => ({
  useMap: () => mapRef.current,
}));

// jsdom has no 2D canvas, so stub the calls that leaflet.heat's renderer makes.
function fakeContext(canvas: HTMLCanvasElement) {
  return {
    canvas,
    beginPath: vi.fn(),
    arc: vi.fn(),
    fill: vi.fn(),
    fillRect: vi.fn(),
    clearRect: vi.fn(),
    drawImage: vi.fn(),
    putImageData: vi.fn(),
    createLinearGradient: () => ({ addColorStop: vi.fn() }),
    getImageData: (_x: number, _y: number, w: number, h: number) => ({
      data: new Uint8ClampedArray(Math.max(w * h * 4, 4)),
    }),
  };
}

const trigpoints = [
  { wgs_lat: '54.5', wgs_long: '-2.5' },
  { wgs_lat: 51.48, wgs_long: -0.01 },
];

function heatLayersOn(map: L.Map) {
  const layers: L.Layer[] = [];
  map.eachLayer((layer) => {
    if ((layer as unknown) instanceof HeatLayer) layers.push(layer);
  });
  return layers;
}

describe('HeatmapLayer', () => {
  let container: HTMLDivElement;

  beforeEach(() => {
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (
      this: HTMLCanvasElement,
    ) {
      return fakeContext(this) as unknown as CanvasRenderingContext2D;
    } as unknown as HTMLCanvasElement['getContext']);

    container = document.createElement('div');
    document.body.appendChild(container);
    mapRef.current = L.map(container).setView([54, -2], 6);
  });

  afterEach(() => {
    mapRef.current?.remove();
    mapRef.current = null;
    container.remove();
    vi.restoreAllMocks();
  });

  it('adds a leaflet.heat layer and its canvas to the map', () => {
    render(<HeatmapLayer trigpoints={trigpoints} />);

    const map = mapRef.current!;
    expect(heatLayersOn(map)).toHaveLength(1);
    expect(
      map.getPane('overlayPane')!.querySelector('canvas.leaflet-heatmap-layer'),
    ).not.toBeNull();
  });

  it('removes the layer and its canvas on unmount', () => {
    const { unmount } = render(<HeatmapLayer trigpoints={trigpoints} />);
    unmount();

    const map = mapRef.current!;
    expect(heatLayersOn(map)).toHaveLength(0);
    expect(map.getContainer().querySelector('canvas.leaflet-heatmap-layer')).toBeNull();
  });

  it('adds nothing when there are no trigpoints', () => {
    render(<HeatmapLayer trigpoints={[]} />);

    expect(heatLayersOn(mapRef.current!)).toHaveLength(0);
  });
});

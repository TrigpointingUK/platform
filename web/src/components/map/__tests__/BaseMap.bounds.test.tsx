import { render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MAP_CONFIG } from '../../../lib/mapConfig';
import BaseMap from '../BaseMap';

// Exercise Leaflet's actual tile selection and the optional Image preloader.
describe('OS Digital coverage at zoom 7', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  function tileRequests(center: [number, number], preload = false) {
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1280);
    vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(800);
    const images = vi.spyOn(HTMLImageElement.prototype, 'src', 'set');
    render(
      <BaseMap center={center} zoom={7} tileLayerId="osDigital" enableTilePreloader={preload} />
    );
    return images.mock.calls
      .map(([url]) => url)
      .filter(url => url.includes('/Outdoor_3857/'))
      .map(url => url.split('/Outdoor_3857/')[1]);
  }

  it('keeps the last column on a wide map at the default centre', () => {
    const { lat, lng } = MAP_CONFIG.defaultCenter;
    const tiles = tileRequests([lat, lng]);
    expect(tiles).toHaveLength(20);
    expect(tiles).toContain('7/64/40.png');
    expect(tiles).not.toContain('7/65/40.png');
  });

  it('keeps preloads and visible tiles inside both edges near Shetland', () => {
    const tiles = tileRequests([60.5, -1.4], true);
    expect(tiles).toContain('7/63/36.png');
    for (const tile of tiles) {
      expect(tile).toMatch(/^7\/6[0-4]\/(3[6-9]|4[0-3])\.png$/);
    }
  });

  it('does not repeat OS tiles a world away', () => {
    expect(tileRequests([54.5, 358])).toEqual([]);
  });
});

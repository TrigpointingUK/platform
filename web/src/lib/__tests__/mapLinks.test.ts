import { describe, it, expect } from 'vitest';
import { generateMapUrl } from '../mapLinks';

// Real trigs: the links must match the grid reference shown on the page
const astonHill = {
  trigId: 917,
  wgsLat: 52.86610177,
  wgsLong: -1.39636447,
  gridRef: 'SK 40733 30015',
  gridSystem: 'gb' as const,
};

describe('generateMapUrl', () => {
  it.each([
    ['SK 40733 30015', '440733_330015'],
    ['HU 62228 93520', '462228_1193520'], // Shetland
    ['SV 88019 08202', '88019_8202'], // Scilly
    ['TQ 59644 85435', '559644_185435'],
    ['NF 92112 69525', '92112_869525'], // Western Isles
  ])('links %s to exactly that point on Streetmap', (gridRef, point) => {
    expect(generateMapUrl('streetmap', { ...astonHill, gridRef })).toBe(
      `https://streetmap.co.uk/grid/${point}_115`
    );
  });

  it('links Isle of Man trigs, which have no grid system, to Streetmap', () => {
    const blackhill = {
      trigId: 8384,
      wgsLat: 54.10649853,
      wgsLong: -4.62586877,
      gridRef: 'SC 28426 71032',
      gridSystem: null,
    };
    expect(generateMapUrl('streetmap', blackhill)).toBe(
      'https://streetmap.co.uk/grid/228426_471032_115'
    );
  });

  it.each(['ie' as const, null])('links Irish trigs to the OSI map (grid system %s)', (gridSystem) => {
    const url = generateMapUrl('streetmap', {
      trigId: 1,
      wgsLat: 53.35,
      wgsLong: -6.26,
      gridRef: 'O 15000 34000',
      gridSystem,
    });
    expect(url).toBe('https://maps.osi.ie/publicviewer/#V2,53.35,-6.26,7');
  });

  it('falls back to Google when the grid reference cannot be read', () => {
    expect(generateMapUrl('streetmap', { ...astonHill, gridRef: '' })).toContain('google.com/maps');
  });
});

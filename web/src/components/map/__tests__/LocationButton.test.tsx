import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import L from 'leaflet';
import LocationButton from '../LocationButton';
import { mockGeolocation } from './test-utils';

// Uses real Leaflet maps, as the bug these cover (PLATFORM-WEB-P) is Leaflet
// throwing when a removed map is moved.

const position = { coords: { latitude: 51.5, longitude: -0.1 } };

const createMap = () => L.map(document.createElement('div')).setView([54, -2], 7);

describe('LocationButton', () => {
  let getCurrentPosition: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    getCurrentPosition = mockGeolocation().getCurrentPositionMock;
  });

  afterEach(() => {
    Reflect.deleteProperty(globalThis.navigator, 'geolocation');
  });

  const answer = () => getCurrentPosition.mock.calls[0][0](position);

  it('centres the map on the location', () => {
    const map = createMap();
    const onLocationFound = vi.fn();
    render(<LocationButton map={map} onLocationFound={onLocationFound} />);

    fireEvent.click(screen.getByRole('button'));
    answer();

    expect(map.getCenter().lat).toBeCloseTo(51.5);
    expect(map.getCenter().lng).toBeCloseTo(-0.1);
    expect(onLocationFound).toHaveBeenCalledExactlyOnceWith(51.5, -0.1);
  });

  it('ignores a location that arrives after leaving the page', () => {
    const map = createMap();
    const onLocationFound = vi.fn();
    const { unmount } = render(<LocationButton map={map} onLocationFound={onLocationFound} />);

    fireEvent.click(screen.getByRole('button'));
    unmount();
    map.remove();

    expect(answer).not.toThrow();
    expect(onLocationFound).not.toHaveBeenCalled();
  });

  it('centres the new map if the map was replaced while waiting', () => {
    const oldMap = createMap();
    const newMap = createMap();
    const oldCallback = vi.fn();
    const newCallback = vi.fn();
    const { rerender } = render(<LocationButton map={oldMap} onLocationFound={oldCallback} />);

    fireEvent.click(screen.getByRole('button'));
    oldMap.remove();
    rerender(<LocationButton map={newMap} onLocationFound={newCallback} />);

    expect(answer).not.toThrow();
    expect(newMap.getCenter().lat).toBeCloseTo(51.5);
    expect(newCallback).toHaveBeenCalledExactlyOnceWith(51.5, -0.1);
    expect(oldCallback).not.toHaveBeenCalled();
  });
});

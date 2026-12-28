import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MapContainer } from 'react-leaflet';
import ViewCycleControl from '../ViewCycleControl';
import { mockGeolocation } from './test-utils';

const position = { coords: { latitude: 51.5, longitude: -0.1 } };

describe('ViewCycleControl', () => {
  let getCurrentPosition: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    getCurrentPosition = mockGeolocation().getCurrentPositionMock;
  });

  afterEach(() => {
    Reflect.deleteProperty(globalThis.navigator, 'geolocation');
  });

  const answer = () => getCurrentPosition.mock.calls[0][0](position);

  const renderControl = () => {
    const onFocusChange = vi.fn();
    const result = render(
      <MapContainer center={[54, -2]} zoom={7} minZoom={5} maxZoom={18}>
        <ViewCycleControl focus="centre" onFocusChange={onFocusChange} allBounds={null} />
      </MapContainer>,
    );
    fireEvent.click(screen.getByRole('button', { name: /location/i }));
    return { ...result, onFocusChange };
  };

  it('moves on to the location once it is found', () => {
    const { onFocusChange } = renderControl();
    answer();
    expect(onFocusChange).toHaveBeenCalledExactlyOnceWith('location');
  });

  it('ignores a location that arrives after the map has gone', () => {
    const { unmount, onFocusChange } = renderControl();
    unmount();
    expect(answer).not.toThrow();
    expect(onFocusChange).not.toHaveBeenCalled();
  });
});

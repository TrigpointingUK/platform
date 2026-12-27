import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, render } from "@testing-library/react";
import { createRef } from "react";
import { MapContainer } from "react-leaflet";
import L from "leaflet";
import PopupOverlapWatcher from "../PopupOverlapWatcher";

const rect = (left: number, top: number, width: number, height: number) =>
  new DOMRect(left, top, width, height);

beforeEach(() => {
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    callback(0);
    return 0;
  });
  // jsdom has no layout: put every popup at the top left of the map
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue(
    rect(0, 0, 200, 150),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("hides only the controls an open popup overlaps, until it closes", () => {
  const covered = document.createElement("button");
  covered.getBoundingClientRect = () => rect(150, 10, 48, 48);
  const clear = document.createElement("button");
  clear.getBoundingClientRect = () => rect(250, 10, 48, 48);
  const getTargets = () => [covered, clear, null];
  const mapRef = createRef<L.Map>();
  render(
    <MapContainer ref={mapRef} center={[54.5, -2]} zoom={6}>
      <PopupOverlapWatcher getTargets={getTargets} />
    </MapContainer>,
  );
  const popup = L.popup({ autoPan: false })
    .setLatLng([54.5, -2])
    .setContent("Test pillar");

  act(() => {
    popup.openOn(mapRef.current!);
  });
  expect(covered).toHaveClass("invisible");
  expect(clear).not.toHaveClass("invisible");

  act(() => {
    mapRef.current!.closePopup();
  });
  expect(covered).not.toHaveClass("invisible");
});

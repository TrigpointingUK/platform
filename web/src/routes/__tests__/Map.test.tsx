import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import {
  createMemoryRouter,
  MemoryRouter,
  RouterProvider,
} from "react-router-dom";
import { MapContainer } from "react-leaflet";
import L from "leaflet";
import type { BaseMapProps } from "../../components/map/types";
import Map from "../Map";

const mapRef = createRef<L.Map>();
const auth = { isAuthenticated: false };
vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => auth,
}));
// Use Leaflet's real viewport and markers without fetching tiles.
vi.mock("../../components/map/BaseMap", () => ({
  default: ({ children, center, zoom }: BaseMapProps) => (
    <MapContainer ref={mapRef} center={center} zoom={zoom}>
      {children}
    </MapContainer>
  ),
}));
vi.mock("../../hooks/useUserProfile", () => ({
  useUserProfile: () => ({ data: undefined }),
}));
vi.mock("../../hooks/useUserLoggedTrigs", () => ({
  useUserLoggedTrigs: () => ({ data: undefined }),
}));
vi.mock("../../hooks/useAreaBoundary", () => ({
  useAreaBoundary: () => ({ data: undefined, isLoading: false }),
}));
const { geojson, pillarAt } = vi.hoisted(() => {
  const pillarAt = (id: number, lon: number, lat: number) => ({
    geometry: { coordinates: [lon, lat] },
    properties: { id, name: "Test pillar", category_code: "PILLAR" },
  });
  const geojson = {
    PILLAR: { type: "FeatureCollection", features: [pillarAt(1, -2, 54.5)] },
  };
  return { geojson, pillarAt };
});
vi.mock("../../hooks/useMapTrigsGeoJSON", () => ({
  useMapTrigsGeoJSON: () => ({ data: geojson, isLoading: false, error: null }),
}));
vi.mock("../../hooks/useMapTrigsWithProgress", () => ({
  useMapTrigsWithProgress: () => ({
    data: [],
    totalCount: 0,
    isLoading: false,
    loadingProgress: 0,
    error: null,
  }),
}));

function renderAtWidth(width: number) {
  vi.stubGlobal("innerWidth", width);
  render(
    <MemoryRouter initialEntries={["/map"]}>
      <Map />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.spyOn(console, "log").mockImplementation(() => {});
  // jsdom does not lay out the map container.
  vi.spyOn(L.Map.prototype, "getSize").mockImplementation(() =>
    L.point(390, 668),
  );
});

afterEach(() => {
  auth.isAuthenticated = false;
  geojson.PILLAR.features = [pillarAt(1, -2, 54.5)];
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Map filter panel", () => {
  it("starts closed on a phone and can be opened and closed", () => {
    renderAtWidth(390);

    fireEvent.click(screen.getByRole("button", { name: "Show map filters" }));
    expect(
      screen.queryByRole("button", { name: "Show map filters" }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Hide map filters" }));
    expect(
      screen.getByRole("button", { name: "Show map filters" }),
    ).toBeInTheDocument();
  });

  it.each([768, 820, 1280])("starts open at %ipx wide", (width) => {
    renderAtWidth(width);

    expect(
      screen.queryByRole("button", { name: "Show map filters" }),
    ).not.toBeInTheDocument();
  });
});

describe("Trigpoints without a position", () => {
  it("skips those at 0,0 with a single warning, but not those on the meridian", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    geojson.PILLAR.features = [
      pillarAt(1, 0, 54.5),
      pillarAt(2, 0, 0),
      pillarAt(3, 0, 0),
    ];
    renderAtWidth(390);

    expect(screen.getAllByAltText("Marker")).toHaveLength(1);
    expect(warn).toHaveBeenCalledExactlyOnceWith(
      "Skipped 2 trigpoint(s) with no ID or position:",
      [2, 3],
    );
  });
});

describe("Map viewport updates", () => {
  it("keeps a signed-in user's marker in place while the map pans", () => {
    auth.isAuthenticated = true;
    renderAtWidth(390);
    const marker = screen.getByAltText("Marker");
    const moveMarker = vi.spyOn(L.Marker.prototype, "setLatLng");

    act(() => {
      mapRef.current!.panBy([20, 0], { animate: false });
    });

    expect(screen.getByAltText("Marker")).toBe(marker);
    expect(moveMarker).not.toHaveBeenCalled();
  });

  // Panning to fit a popup into a short map can push its marker well outside
  // the viewport.
  it("removes a marker panned out of view, unless its popup was opened", () => {
    renderAtWidth(390);
    const pan = (y: number) =>
      act(() => {
        mapRef.current!.panBy([0, y], { animate: false });
      });

    pan(2000);
    expect(screen.queryByAltText("Marker")).not.toBeInTheDocument();

    pan(-2000);
    fireEvent.click(screen.getByAltText("Marker"));
    pan(2000);
    expect(screen.getByAltText("Marker")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View Details" })).toBeInTheDocument();
  });

  it("replaces the URL once for a pan and ignores repeated viewport events", () => {
    const router = createMemoryRouter([{ path: "/map", element: <Map /> }], {
      initialEntries: ["/map"],
    });
    render(<RouterProvider router={router} />);
    const navigate = vi.spyOn(router, "navigate");
    const map = mapRef.current!;

    act(() => {
      map.panBy([20, 0], { animate: false });
    });
    act(() => {
      map.fire("moveend");
    });
    act(() => {
      map.fire("zoomend");
    });

    expect(navigate).toHaveBeenCalledTimes(1);
    expect(router.state.historyAction).toBe("REPLACE");
    const params = new URLSearchParams(router.state.location.search);
    expect(params.get("lon")).toBe(map.getCenter().lng.toFixed(5));
  });
});

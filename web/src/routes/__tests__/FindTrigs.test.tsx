import { useState } from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen, fireEvent } from "@testing-library/react";
import { createMemoryRouter, MemoryRouter, RouterProvider, useLocation } from "react-router-dom";
import FindTrigs from "../FindTrigs";
import { useInfiniteTrigs } from "../../hooks/useInfiniteTrigs";

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({ isAuthenticated: false }),
}));

vi.mock("../../hooks/useInfiniteTrigs", () => ({
  useInfiniteTrigs: vi.fn(() => ({
    data: undefined,
    fetchNextPage: vi.fn(),
    hasNextPage: false,
    isFetchingNextPage: false,
    isLoading: false,
    error: null,
  })),
}));

vi.mock("../../hooks/useUserLoggedTrigs", () => ({
  useUserLoggedTrigs: () => ({ data: undefined }),
}));

vi.mock("../../hooks/useAreasContaining", () => ({
  useAreasContaining: () => ({ data: undefined, isLoading: false }),
}));

vi.mock("../../hooks/useUserProfile", () => ({
  useUserProfile: () => ({ data: undefined }),
}));

vi.mock("../../components/trigs/LocationSearch", () => ({
  // Like the real component, only reads defaultLocation when it mounts
  LocationSearch: ({ defaultLocation }: { defaultLocation?: { name: string } }) => {
    const [name] = useState(defaultLocation?.name ?? "");
    return <output data-testid="location-box">{name}</output>;
  },
}));

function UrlProbe() {
  const { pathname, search } = useLocation();
  return <output data-testid="url">{pathname + search}</output>;
}

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <FindTrigs />
      <UrlProbe />
    </MemoryRouter>,
  );
}

const currentUrl = () => screen.getByTestId("url").textContent ?? "";
const urlMaxKm = () => new URLSearchParams(currentUrl().split("?")[1]).get("maxKm");
const requestedMaxKm = () => vi.mocked(useInfiniteTrigs).mock.lastCall?.[0]?.maxKm;
const slider = () => screen.getByLabelText("Maximum distance filter");

const BUXTON = "/trigs?lat=53.2585&lon=-1.9106&location=Buxton";

describe("FindTrigs distance filter", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it("has no distance limit by default", () => {
    renderAt(BUXTON);

    expect(slider()).toHaveAttribute("aria-valuetext", "No limit");
    expect(requestedMaxKm()).toBeUndefined();
    expect(urlMaxKm()).toBeNull();
  });

  it("keeps an unlimited distance after a reload", () => {
    const { unmount } = renderAt(`${BUXTON}&maxKm=50`);
    expect(slider()).toHaveAttribute("aria-valuetext", "50 km");
    expect(requestedMaxKm()).toBe(50);

    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(slider()).toHaveAttribute("aria-valuetext", "No limit");

    // Reload: a fresh mount from whatever URL the page left behind
    const reloadUrl = currentUrl();
    unmount();
    vi.mocked(useInfiniteTrigs).mockClear();
    renderAt(reloadUrl);

    expect(slider()).toHaveAttribute("aria-valuetext", "No limit");
    expect(requestedMaxKm()).toBeUndefined();
  });
});

describe("FindTrigs navigation while already on the page", () => {
  const LEEDS = "/trigs?lat=53.7974&lon=-1.5438&location=Leeds";
  const renderRouterAt = (url: string) => {
    const router = createMemoryRouter(
      [{ path: "/trigs", element: <><FindTrigs /><UrlProbe /></> }],
      { initialEntries: [url] },
    );
    render(<RouterProvider router={router} />);
    return router;
  };
  const urlParam = (name: string) => new URLSearchParams(currentUrl().split("?")[1]).get(name);
  const requested = () => vi.mocked(useInfiniteTrigs).mock.lastCall?.[0];

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("recentres on the new location", async () => {
    const router = renderRouterAt(BUXTON);

    await act(async () => router.navigate(LEEDS));

    expect(requested()).toMatchObject({ lat: 53.7974, lon: -1.5438 });
    expect(urlParam("location")).toBe("Leeds");
    expect(urlParam("lat")).toBe("53.7974");
    expect(screen.getByTestId("location-box")).toHaveTextContent("Leeds");
  });

  it("keeps the other filters but drops the old location's area", async () => {
    const router = renderRouterAt(`${BUXTON}&statuses=10,30&maxKm=50&showLogged=false&areaId=7&areaName=County`);
    expect(requested()?.areaId).toBe(7);

    await act(async () => router.navigate(LEEDS));

    expect(requested()).toMatchObject({ statusIds: [10, 30], maxKm: 50, showLogged: false });
    expect(requested()?.areaId).toBeUndefined();
    expect(urlParam("areaId")).toBeNull();
  });

  it("returns to the previous location on Back", async () => {
    const router = renderRouterAt(`${BUXTON}&areaId=7&areaName=County`);
    await act(async () => router.navigate(LEEDS));

    await act(async () => router.navigate(-1));

    expect(requested()).toMatchObject({ lat: 53.2585, lon: -1.9106, areaId: 7 });
    expect(urlParam("location")).toBe("Buxton");
    expect(screen.getByTestId("location-box")).toHaveTextContent("Buxton");
  });

  it("keeps the current location when the new URL has none", async () => {
    const router = renderRouterAt(BUXTON);

    await act(async () => router.navigate("/trigs"));

    expect(requested()).toMatchObject({ lat: 53.2585, lon: -1.9106 });
    expect(urlParam("location")).toBe("Buxton");
  });

  it("is not overridden by a device location that arrives late", async () => {
    const getCurrentPosition = vi.fn();
    vi.stubGlobal("navigator", { geolocation: { getCurrentPosition } });
    const router = renderRouterAt("/trigs");
    const [onSuccess, onError] = getCurrentPosition.mock.calls[0];

    await act(async () => router.navigate(LEEDS));
    await act(async () => onSuccess({ coords: { latitude: 51.5, longitude: -0.1 } }));
    await act(async () => onError({ message: "denied" }));

    expect(requested()).toMatchObject({ lat: 53.7974, lon: -1.5438 });
    expect(urlParam("location")).toBe("Leeds");
  });
});

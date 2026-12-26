import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Map from "../Map";

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({ isAuthenticated: false }),
}));
// Leave out the map itself: only the filter panel is under test.
vi.mock("../../components/map/BaseMap", () => ({
  default: () => <div data-testid="base-map" />,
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
vi.mock("../../hooks/useMapTrigsGeoJSON", () => ({
  useMapTrigsGeoJSON: () => ({ data: undefined, isLoading: false, error: null }),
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

describe("Map filter panel", () => {
  beforeEach(() => {
    vi.spyOn(console, "log").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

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

import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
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
  LocationSearch: () => null,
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

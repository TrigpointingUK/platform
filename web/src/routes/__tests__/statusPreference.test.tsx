import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import FindTrigs from "../FindTrigs";
import Logs from "../Logs";
import Map from "../Map";

// The signed-in user's profile, which arrives some time after the page renders
let profile: object | undefined;

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({ isAuthenticated: false, isLoading: false }),
}));
vi.mock("../../hooks/useUserProfile", () => ({
  useUserProfile: (id: string) => ({ data: id === "me" ? profile : undefined }),
}));
vi.mock("../../components/map/BaseMap", () => ({ default: () => null }));
vi.mock("../../components/trigs/StatusFilter", () => ({
  StatusFilter: ({
    selectedStatuses,
    onToggleStatus,
  }: {
    selectedStatuses: number[];
    onToggleStatus: (id: number) => void;
  }) => (
    <button data-testid="statuses" onClick={() => onToggleStatus(60)}>
      {selectedStatuses.join(",")}
    </button>
  ),
}));

const PAGES = [
  { path: "/trigs", element: () => <FindTrigs />, query: "lat=53.2585&lon=-1.9106&location=Buxton" },
  { path: "/logs", element: () => <Logs />, query: "" },
  { path: "/map", element: () => <Map />, query: "" },
];

function openPage({ path, element }: (typeof PAGES)[number], query: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path, element: element() }], {
    initialEntries: [`${path}?${query}`],
  });
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return {
    ...view,
    urlStatuses: () => new URLSearchParams(router.state.location.search).get("statuses"),
    url: () => router.state.location.search.slice(1),
    profileArrives: async (categories: string[]) => {
      profile = { prefs: { ui_prefs: { default_categories: categories } } };
      // Any navigation re-renders the page, which then sees the profile
      await act(async () => {
        await router.navigate(router.state.location, { replace: true });
      });
    },
  };
}

const selected = () => screen.getByTestId("statuses").textContent;

describe.each(PAGES)("Default Trigpoint Types preference on $path", (page) => {
  beforeEach(() => {
    profile = undefined;
    localStorage.clear();
    vi.spyOn(console, "log").mockImplementation(() => {});
    // Leave data requests pending: only the filter matters here
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows pillars and FBMs until a preference is known", () => {
    openPage(page, page.query);
    expect(selected()).toBe("10,20");
  });

  it("applies the preference when the profile arrives after the page", async () => {
    const { profileArrives } = openPage(page, page.query);
    await profileArrives(["PILLAR", "ACTIVE"]);
    expect(selected()).toBe("10,50");
  });

  it("does not save the default in the URL as if the user had chosen it", async () => {
    const { url, urlStatuses, unmount } = openPage(page, page.query);
    expect(urlStatuses()).toBeNull();

    // e.g. a guest signs in and is returned to the same URL
    const savedUrl = url();
    unmount();
    profile = { prefs: { ui_prefs: { default_categories: ["ACTIVE"] } } };
    openPage(page, savedUrl);
    expect(selected()).toBe("50");
  });

  it("keeps statuses given in the URL", async () => {
    const { profileArrives } = openPage(page, `${page.query}&statuses=30`);
    await profileArrives(["PILLAR", "ACTIVE"]);
    expect(selected()).toBe("30");
  });

  it("keeps a choice made before the profile arrives", async () => {
    const { profileArrives, urlStatuses } = openPage(page, page.query);
    fireEvent.click(screen.getByTestId("statuses"));
    await profileArrives(["ACTIVE"]);
    expect(selected()).toBe("10,20,60");
    expect(urlStatuses()).toBe("10,20,60");
  });

  it("remembers that every type was chosen after a reload", () => {
    const { url, unmount } = openPage(page, `${page.query}&statuses=10,20,30,40,50`);
    fireEvent.click(screen.getByTestId("statuses"));

    const savedUrl = url();
    unmount();
    openPage(page, savedUrl);
    expect(selected()).toBe("10,20,30,40,50,60");
  });
});

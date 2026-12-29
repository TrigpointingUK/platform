/** While on trial, the new site news is only for member 1. */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { ThemeProvider } from "../../../contexts/ThemeProvider";
import Home from "../../../routes/Home";
import Header from "../../layout/Header";
import NewsPreviewRoute from "../NewsPreviewRoute";

const ADMIN = { "https://trigpointing.uk/roles": ["api-admin"] };
const { auth } = vi.hoisted(() => ({
  auth: {
    isAuthenticated: true,
    isLoading: false,
    user: undefined as Record<string, unknown> | undefined,
    getAccessTokenSilently: vi.fn(async () => "token"),
    loginWithRedirect: vi.fn(),
    logout: vi.fn(),
  },
}));
vi.mock("@auth0/auth0-react", () => ({ useAuth0: () => auth }));
vi.mock("../../layout/Sidebar", () => ({ default: () => null }));

const requests: string[] = [];
let profile: () => Response | Promise<Response>;
let answered = 0;
const json = (body: unknown) => Response.json(body);

beforeEach(() => {
  localStorage.clear();
  requests.length = 0;
  answered = 0;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input instanceof Request ? input.url : input);
    requests.push(url);
    if (url.includes("/v1/users/me")) {
      const response = await profile();
      answered++;
      return response;
    }
    if (url.includes("/v1/news/dismissals")) return json({ news_ids: [] });
    if (url.includes("/v1/news")) {
      return json([{
        id: 7, title: "New style", summary: "x", link: null, is_important: true,
        publish_on: "2026-12-01", expires_on: null,
      }]);
    }
    if (url === "/news.yaml") {
      return new Response("- id: 1\n  date: '2025-11-28'\n  title: Old style\n  summary: x\n");
    }
    if (url.includes("/v1/stats/site")) {
      return json({
        total_trigs: 1, total_members: 1, total_logs: 1, total_photos: 1,
        recent_logs_7d: 0, recent_users_30d: 0,
      });
    }
    return json({ items: [] });
  }));
});

function renderSite(path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </MemoryRouter>
    </ThemeProvider>
  );
  return render(
    <>
      <Header />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route element={<NewsPreviewRoute />}>
          <Route path="/news" element={<p>News page</p>} />
          <Route path="/admin/news" element={<p>News page</p>} />
        </Route>
      </Routes>
    </>,
    { wrapper }
  );
}

const openBurgerMenu = () =>
  fireEvent.click(document.querySelector<HTMLButtonElement>("header button.md\\:hidden")!);

const signIn = (id: number, claims = {}) => {
  Object.assign(auth, { isAuthenticated: true, user: { sub: `auth0|${id}`, name: "Me", ...claims } });
  profile = () => json({ id, auth0_user_id: `auth0|${id}`, name: "Me" });
};

it("gives member 1 the bell, strip, menu link and pages in place of the old card", async () => {
  signIn(1);
  const { unmount } = renderSite();
  expect(await screen.findByRole("button", { name: "Site news, 1 unread" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Important news" })).toHaveTextContent("New style");
  expect(screen.queryByText("Recent Site News")).toBeNull();
  openBurgerMenu();
  expect(screen.getByRole("link", { name: "Site news" })).toHaveAttribute("href", "/news");
  unmount();

  renderSite("/news");
  expect(await screen.findByText("News page")).toBeInTheDocument();
});

it.each([
  ["another member", () => signIn(2)],
  ["another admin", () => signIn(4, ADMIN)],
  ["a visitor who isn't signed in", () => {
    Object.assign(auth, { isAuthenticated: false, user: undefined });
  }],
  ["a member whose profile is still loading", () => {
    signIn(1);
    profile = () => new Promise<Response>(() => {});
  }],
  ["a member whose profile fails to load", () => {
    signIn(1);
    profile = () => new Response("", { status: 500 });
  }],
])("leaves the site as it was for %s", async (who, arrange) => {
  arrange();
  // A profile that never loads leaves the new pages on a spinner
  const settled = who.includes("still loading")
    ? undefined
    : () => expect(answered).toBeGreaterThanOrEqual(auth.isAuthenticated ? 1 : 0);
  const { unmount } = renderSite();
  expect(await screen.findByText("Old style")).toBeInTheDocument();
  if (settled) await waitFor(settled);
  expect(screen.queryByRole("button", { name: /site news/i })).toBeNull();
  expect(screen.queryByRole("region", { name: "Important news" })).toBeNull();
  openBurgerMenu();
  expect(screen.queryByRole("link", { name: "Site news" })).toBeNull();
  unmount();

  for (const path of ["/news", "/admin/news"]) {
    const page = renderSite(path);
    if (settled) await screen.findByText("404 - Not Found");
    expect(screen.queryByText("News page")).toBeNull();
    page.unmount();
  }
  expect(requests.filter((url) => url.includes("/v1/news"))).toEqual([]);
});

it("shows Not Found on the new pages to other members", async () => {
  signIn(2);
  renderSite("/news");
  expect(await screen.findByText("404 - Not Found")).toBeInTheDocument();
});

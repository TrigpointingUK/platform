/** Site news in the real header and home page. */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { ThemeProvider } from "../../../contexts/ThemeProvider";
import Home from "../../../routes/Home";
import Header from "../../layout/Header";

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

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input instanceof Request ? input.url : input);
    if (url.includes("/v1/users/me")) return Response.json({ id: 2, name: "Me" });
    if (url.includes("/v1/news/dismissals")) return Response.json({ news_ids: [] });
    if (url.includes("/v1/news")) {
      return Response.json([{
        id: 7, title: "Big news", summary: "x", link: null, is_important: true,
        publish_on: "2026-12-01", expires_on: null,
      }]);
    }
    if (url.includes("/v1/stats/site")) {
      return Response.json({
        total_trigs: 1, total_members: 1, total_logs: 1, total_photos: 1,
        recent_logs_7d: 0, recent_users_30d: 0,
      });
    }
    return Response.json({ items: [] });
  }));
});

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <ThemeProvider>
      <MemoryRouter>
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </MemoryRouter>
    </ThemeProvider>
  );
  return render(<><Header /><Home /></>, { wrapper });
}

it.each([
  ["a member", { isAuthenticated: true, user: { sub: "auth0|2", name: "Me" } }],
  ["a visitor who isn't signed in", { isAuthenticated: false, user: undefined }],
])("shows the bell, strip and menu link to %s", async (_who, state) => {
  Object.assign(auth, state);
  renderHome();
  expect(await screen.findByRole("button", { name: "Site news, 1 unread" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Important news" })).toHaveTextContent("Big news");
  fireEvent.click(document.querySelector<HTMLButtonElement>("header button.md\\:hidden")!);
  expect(screen.getByRole("link", { name: "Site news" })).toHaveAttribute("href", "/news");
});

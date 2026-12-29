import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { authenticatedGet, authenticatedPost, fetchSiteNews, type SiteNewsItem } from "../../../lib/api";
import { addDays, ukToday } from "../../../lib/newsFormat";
import { SIGNED_OUT, dismiss, dismissalsFor, getDismissalsSnapshot, saveNews } from "../../../lib/newsStorage";
import NewsBell from "../NewsBell";
import NewsStrip from "../NewsStrip";

const { auth, preview } = vi.hoisted(() => ({
  auth: {
    isAuthenticated: true,
    isLoading: false,
    user: { sub: "auth0|1" } as { sub: string } | undefined,
    getAccessTokenSilently: vi.fn(),
  },
  preview: { enabled: true, isLoading: false },
}));
vi.mock("@auth0/auth0-react", () => ({ useAuth0: () => auth }));
vi.mock("../../../hooks/useNewsPreview", () => ({ useNewsPreview: () => preview }));
vi.mock("../../../lib/api", () => ({
  authenticatedGet: vi.fn(),
  authenticatedPost: vi.fn(),
  fetchSiteNews: vi.fn(),
}));

const today = ukToday();
const item = (id: number, title: string, extra: Partial<SiteNewsItem> = {}): SiteNewsItem => ({
  id,
  title,
  summary: `About ${title}`,
  link: null,
  is_important: false,
  publish_on: today,
  expires_on: null,
  ...extra,
});
const routine = item(1, "Routine");
const important = item(2, "Important", { is_important: true });

function renderNews() {
  const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </MemoryRouter>
  );
  return render(<><NewsBell /><NewsStrip /></>, { wrapper });
}

const bell = (name: string | RegExp) => screen.findByRole("button", { name });
const strip = () => screen.queryByRole("region", { name: "Important news" });
const mine = () => dismissalsFor(getDismissalsSnapshot(), "auth0|1");
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });

beforeEach(() => {
  localStorage.clear();
  Object.assign(auth, { isAuthenticated: true, isLoading: false, user: { sub: "auth0|1" } });
  preview.enabled = true;
  vi.mocked(fetchSiteNews).mockReset().mockResolvedValue([routine, important]);
  vi.mocked(authenticatedGet).mockReset().mockResolvedValue({ news_ids: [] });
  vi.mocked(authenticatedPost).mockReset().mockResolvedValue({ news_ids: [] });
});

describe("for a member", () => {
  it("counts unread news on the bell, and shows only important news on the page", async () => {
    renderNews();
    fireEvent.click(await bell("Site news, 2 unread"));

    const panel = screen.getByRole("region", { name: "Site news" });
    expect(within(panel).getByText("Routine")).toBeInTheDocument();
    expect(within(panel).getByText("Important")).toBeInTheDocument();
    expect(within(strip()!).getByText("Important")).toBeInTheDocument();
    expect(within(strip()!).queryByText("Routine")).toBeNull();
    // Reading isn't dismissing
    expect(authenticatedPost).not.toHaveBeenCalled();
  });

  it("dismisses from the page in both places, and tells the API", async () => {
    renderNews();
    await bell("Site news, 2 unread");
    fireEvent.click(within(strip()!).getByRole("button", { name: 'Dismiss "Important"' }));

    expect(strip()).toBeNull();
    await bell("Site news, 1 unread");
    await waitFor(() => expect(mine()).toEqual({ dismissed: [2], pending: [] }));
    expect(authenticatedPost).toHaveBeenCalledExactlyOnceWith(
      expect.stringMatching(/\/v1\/news\/dismissals$/),
      { news_ids: [2] },
      auth.getAccessTokenSilently
    );
  });

  it("marks everything read at once", async () => {
    renderNews();
    fireEvent.click(await bell("Site news, 2 unread"));
    fireEvent.click(screen.getByRole("button", { name: "Mark all read" }));

    expect(screen.getByText("No unread news")).toBeInTheDocument();
    expect(strip()).toBeNull();
    await waitFor(() => expect(mine().pending).toEqual([]));
    expect(vi.mocked(authenticatedPost).mock.calls.map(([, body]) => body)).toEqual([
      { news_ids: [1, 2] },
    ]);
  });

  it("sends each dismissal once when several are made quickly", async () => {
    renderNews();
    fireEvent.click(await bell("Site news, 2 unread"));
    const panel = screen.getByRole("region", { name: "Site news" });
    fireEvent.click(within(panel).getByRole("button", { name: 'Dismiss "Routine"' }));
    fireEvent.click(within(panel).getByRole("button", { name: 'Dismiss "Important"' }));

    await waitFor(() => expect(mine()).toEqual({ dismissed: [1, 2], pending: [] }));
    expect(vi.mocked(authenticatedPost).mock.calls.map(([, body]) => body)).toEqual([
      { news_ids: [1] },
      { news_ids: [2] },
    ]);
  });

  it("shows nothing until it knows what was dismissed on other devices", async () => {
    let answer!: (value: { news_ids: number[] }) => void;
    vi.mocked(authenticatedGet).mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    renderNews();
    await waitFor(() => expect(authenticatedGet).toHaveBeenCalled());
    expect(strip()).toBeNull();
    expect(screen.getByRole("button", { name: "Site news" })).toBeInTheDocument();

    answer({ news_ids: [2] });
    await bell("Site news, 1 unread");
    expect(strip()).toBeNull();
  });

  it("shows the news if dismissals can't be fetched", async () => {
    vi.mocked(authenticatedGet).mockRejectedValue(new Error("HTTP 500"));
    renderNews();
    await bell("Site news, 2 unread");
  });

  it("makes no requests when recent news has all been dismissed", async () => {
    saveNews([routine, important]);
    localStorage.setItem(
      "trigpointing_news_dismissals",
      JSON.stringify({ "auth0|1": { dismissed: [1, 2], pending: [] } })
    );
    renderNews();
    await settle();
    expect(screen.getByRole("button", { name: "Site news" })).toBeInTheDocument();
    expect(fetchSiteNews).not.toHaveBeenCalled();
    expect(authenticatedGet).not.toHaveBeenCalled();
    expect(authenticatedPost).not.toHaveBeenCalled();
  });

  it("keeps an item hidden if saving fails, and sends it again on the next page load", async () => {
    vi.mocked(authenticatedPost).mockRejectedValueOnce(new Error("offline"));
    const { unmount } = renderNews();
    await bell("Site news, 2 unread");
    fireEvent.click(within(strip()!).getByRole("button", { name: 'Dismiss "Important"' }));
    await settle();
    expect(authenticatedPost).toHaveBeenCalledTimes(1);
    expect(mine()).toEqual({ dismissed: [2], pending: [2] });
    unmount();

    renderNews();
    await waitFor(() => expect(mine()).toEqual({ dismissed: [2], pending: [] }));
    expect(authenticatedPost).toHaveBeenCalledTimes(2);
    expect(strip()).toBeNull();
  });

  it("ignores items that have expired since they were stored", async () => {
    saveNews([item(3, "Old", { expires_on: addDays(today, -1) }), routine]);
    renderNews();
    await bell("Site news, 1 unread");
  });
});

describe("signed out", () => {
  beforeEach(() => Object.assign(auth, { isAuthenticated: false, user: undefined }));

  it("remembers dismissals in the browser without contacting the API", async () => {
    const { unmount } = renderNews();
    await bell("Site news, 2 unread");
    fireEvent.click(within(strip()!).getByRole("button", { name: 'Dismiss "Important"' }));
    await bell("Site news, 1 unread");
    unmount();

    renderNews();
    await bell("Site news, 1 unread");
    expect(strip()).toBeNull();
    expect(authenticatedGet).not.toHaveBeenCalled();
    expect(authenticatedPost).not.toHaveBeenCalled();
  });

  it("gives them to the member who signs in", async () => {
    dismiss(SIGNED_OUT, [2]);
    Object.assign(auth, { isAuthenticated: true, user: { sub: "auth0|1" } });
    renderNews();
    await bell("Site news, 1 unread");
    await waitFor(() => expect(mine()).toEqual({ dismissed: [2], pending: [] }));
    expect(vi.mocked(authenticatedPost).mock.calls[0][1]).toEqual({ news_ids: [2] });
    expect(strip()).toBeNull();
  });
});

describe("the panel", () => {
  it("closes on Escape, returning to the bell, and on a click elsewhere", async () => {
    renderNews();
    const button = await bell("Site news, 2 unread");
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("region", { name: "Site news" })).toBeNull();
    expect(button).toHaveFocus();

    fireEvent.click(button);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("region", { name: "Site news" })).toBeNull();
  });

  it("links to pages here and elsewhere, but never to a script", async () => {
    vi.mocked(fetchSiteNews).mockResolvedValue([
      item(1, "Here", { link: "/map" }),
      item(2, "There", { link: "https://forum.trigpointing.uk/" }),
      item(3, "Nowhere", { link: "javascript:alert(1)" }),
    ]);
    renderNews();
    fireEvent.click(await bell("Site news, 3 unread"));
    const links = screen.getAllByRole("link", { name: /read more/i });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/map",
      "https://forum.trigpointing.uk/",
    ]);
  });
});

it("does nothing for anyone not on the trial", async () => {
  preview.enabled = false;
  saveNews([important]);
  dismiss("auth0|1", [9]);
  renderNews();
  await settle();
  expect(strip()).toBeNull();
  expect(fetchSiteNews).not.toHaveBeenCalled();
  expect(authenticatedGet).not.toHaveBeenCalled();
  expect(authenticatedPost).not.toHaveBeenCalled();
});

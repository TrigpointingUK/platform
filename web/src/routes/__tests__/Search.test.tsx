import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import Search from "../Search";

vi.mock("../../components/layout/Header", () => ({ default: () => null }));

const user = (n: number) => ({
  type: "user",
  name: `Member ${n}`,
  lat: 54,
  lon: -2,
  id: String(n),
});
const users = (from: number, to: number) =>
  Array.from({ length: to - from }, (_, i) => user(from + i));
const category = (items: unknown[] = [], total = items.length) => ({
  total,
  items,
  has_more: total > items.length,
  query: "q",
});
const unified = (overrides = {}) => ({
  query: "q",
  trigpoints: category(),
  station_numbers: category(),
  places: category(),
  users: category(),
  postcodes: category(),
  coordinates: category(),
  log_substring: category(),
  log_regex: category(),
  ...overrides,
});

const fetchMock = vi.fn();
const requests = () =>
  fetchMock.mock.calls.map(([url]) => String(url).split("/locations/search/")[1]);
const respondWith = (responses: Record<string, unknown>) =>
  fetchMock.mockImplementation(async (url: string) => {
    const path = url.split("/locations/search/")[1].split("?")[0];
    return path in responses
      ? { ok: true, json: async () => responses[path] }
      : { ok: false, status: 500 };
  });

let scrollToEnd: () => void;

function renderSearch(query: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/search?q=${encodeURIComponent(query)}`]}>
        <Search />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Search", () => {
  beforeEach(() => {
    localStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    const observers = new Set<() => void>();
    scrollToEnd = () => [...observers].forEach((notify) => notify());
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        notify: () => void;
        constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
          this.notify = () => callback([{ isIntersecting: true }]);
        }
        observe() {
          observers.add(this.notify);
        }
        disconnect() {
          observers.delete(this.notify);
        }
      }
    );
  });

  afterEach(() => vi.unstubAllGlobals());

  it("sends one request for a plain text search", async () => {
    respondWith({ all: unified({ users: category(users(0, 2)) }) });
    renderSearch("member");

    expect(await screen.findByText("Member 1")).toBeInTheDocument();
    expect(requests()).toEqual(["all?q=member&limit=20&include_log_regex=false"]);
  });

  it("fetches later pages of a category only when scrolled", async () => {
    respondWith({
      all: unified({ users: category(users(0, 20), 21) }),
      users: { ...category(users(20, 21), 21), has_more: false },
    });
    renderSearch("member");
    await screen.findByText("Member 19");
    expect(screen.queryByText("Member 20")).not.toBeInTheDocument();

    act(() => scrollToEnd());

    expect(await screen.findByText("Member 20")).toBeInTheDocument();
    expect(screen.getByText("Member 0")).toBeInTheDocument();
    expect(requests().slice(1)).toEqual(["users?q=member&skip=20&limit=20"]);

    act(() => scrollToEnd());
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it("adds a regex request if the query has regex characters", async () => {
    respondWith({ all: unified(), "logs/regex": category() });
    renderSearch("trig.*pillar");

    expect(await screen.findByText(/No results found/)).toBeInTheDocument();
    expect(requests().sort()).toEqual([
      "all?q=trig.*pillar&limit=20&include_log_regex=false",
      "logs/regex?q=trig.*pillar&skip=0&limit=20",
    ]);
  });

  it("shows other results while a regex search is still running", async () => {
    fetchMock.mockImplementation((url: string) =>
      url.includes("/logs/regex")
        ? new Promise(() => {})
        : Promise.resolve({
            ok: true,
            json: async () => unified({ users: category(users(0, 1)) }),
          })
    );
    renderSearch("member.*");

    expect(await screen.findByText("Member 0")).toBeInTheDocument();
  });

  it("says that search failed instead of reporting no results", async () => {
    respondWith({});
    renderSearch("member");

    expect(await screen.findByRole("alert")).toHaveTextContent("Search isn't working");
    expect(screen.queryByText(/No results found/)).not.toBeInTheDocument();
  });
});

import { Suspense } from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import { createMemoryRouter, Outlet, RouterProvider, useRouteError } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ErrorBoundary from "../components/ErrorBoundary";

const chunkError = new TypeError("Importing a module script failed.");
const reload = vi.fn();
const fetchMock = vi.fn();

async function renderLazy(...loads: (() => Promise<{ default: () => React.ReactNode }>)[]) {
  // A fresh module per call stands in for a fresh page load.
  vi.resetModules();
  const { lazyWithReload } = await import("./lazyWithReload");
  const pages = loads.map((load) => lazyWithReload(load));
  await act(async () => {
    render(
      <ErrorBoundary>
        <Suspense fallback="Loading">
          {pages.map((Page, i) => <Page key={i} />)}
        </Suspense>
      </ErrorBoundary>,
    );
  });
}

describe("lazyWithReload", () => {
  beforeEach(() => {
    vi.stubGlobal("location", { reload });
    vi.stubGlobal("fetch", fetchMock.mockResolvedValue({ ok: true, type: "basic" }));
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    sessionStorage.clear();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    reload.mockReset();
    fetchMock.mockReset();
  });

  it("renders a chunk that loads", async () => {
    await renderLazy(async () => ({ default: () => "Page" }));
    expect(screen.getByText("Page")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("reloads once when several chunks fail, without showing an error", async () => {
    const fail = () => Promise.reject(chunkError);
    await renderLazy(fail, fail);
    expect(reload).toHaveBeenCalledOnce();
    expect(screen.getByText("Loading")).toBeInTheDocument();
  });

  it("shows the error if the chunk still fails after the reload", async () => {
    sessionStorage.setItem("chunkLastReload", String(Date.now() - 1000));
    await renderLazy(() => Promise.reject(chunkError));
    expect(reload).not.toHaveBeenCalled();
    expect(screen.getByText("This page couldn't be loaded")).toBeInTheDocument();
  });

  it("reloads again for a later deployment", async () => {
    sessionStorage.setItem("chunkLastReload", String(Date.now() - 6 * 60 * 1000));
    await renderLazy(() => Promise.reject(chunkError));
    expect(reload).toHaveBeenCalledOnce();
  });

  it("does not reload while the site is unreachable, or use up the attempt", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await renderLazy(() => Promise.reject(chunkError));
    expect(reload).not.toHaveBeenCalled();
    expect(sessionStorage.getItem("chunkLastReload")).toBeNull();
  });

  describe("when the visitor left before the site was found to be unreachable", () => {
    async function failThenLeave() {
      vi.resetModules();
      const { lazyWithReload } = await import("./lazyWithReload");
      const load = vi.fn().mockRejectedValue(chunkError);
      const Page = lazyWithReload(load);
      const visit = () =>
        act(async () => {
          render(
            <ErrorBoundary>
              <Suspense fallback="Loading"><Page /></Suspense>
            </ErrorBoundary>,
          );
        });

      let loseConnection!: (error: Error) => void;
      fetchMock.mockReturnValueOnce(new Promise((_, reject) => { loseConnection = reject; }));
      vi.stubGlobal("location", { reload, pathname: "/photos/1" });
      await visit();
      cleanup();
      vi.stubGlobal("location", { reload, pathname: "/logs/1" });
      await act(async () => loseConnection(new TypeError("Failed to fetch")));
      expect(reload).not.toHaveBeenCalled();

      vi.stubGlobal("location", { reload, pathname: "/photos/1" });
      return { load, visit };
    }

    it("reloads on the next visit instead of showing the old error", async () => {
      const { load, visit } = await failThenLeave();
      await visit();
      expect(reload).toHaveBeenCalledOnce();
      expect(load).toHaveBeenCalledOnce();
      expect(screen.getByText("Loading")).toBeInTheDocument();
    });

    it("shows the error on the next visit if the site is still unreachable", async () => {
      const { visit } = await failThenLeave();
      fetchMock.mockClear().mockRejectedValue(new TypeError("Failed to fetch"));
      await visit();
      expect(fetchMock).toHaveBeenCalledOnce();
      expect(reload).not.toHaveBeenCalled();
      expect(screen.getByText("This page couldn't be loaded")).toBeInTheDocument();
    });
  });

  describe("lazyRoute", () => {
    async function openPage(load: () => Promise<{ default: () => React.ReactNode }>) {
      vi.resetModules();
      const { lazyRoute } = await import("./lazyWithReload");
      vi.stubGlobal("location", { reload, pathname: "/" });
      const router = createMemoryRouter([
        {
          element: <Suspense fallback="Loading"><Outlet /></Suspense>,
          errorElement: <PassOn />,
          children: [
            { path: "/", element: "Home" },
            { path: "/photos", ...lazyRoute(load) },
          ],
        },
      ]);
      // A browser router changes the address when the navigation finishes
      router.subscribe(({ location: { pathname } }) => {
        vi.stubGlobal("location", { reload, pathname });
      });
      reload.mockImplementation(() => reloaded.push(location.pathname));
      await act(async () => {
        render(<ErrorBoundary><RouterProvider router={router} /></ErrorBoundary>);
      });
      await act(() => router.navigate("/photos"));
    }
    const PassOn = () => { throw useRouteError(); };
    let reloaded: string[];
    beforeEach(() => { reloaded = []; });

    it("opens the page", async () => {
      await openPage(async () => ({ default: () => "Photos" }));
      expect(screen.getByText("Photos")).toBeInTheDocument();
      expect(reload).not.toHaveBeenCalled();
    });

    it("reloads at the new page's address, not the previous one's", async () => {
      await openPage(() => Promise.reject(chunkError));
      expect(reloaded).toEqual(["/photos"]);
    });

    it("shows the error if the site is unreachable", async () => {
      fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
      await openPage(() => Promise.reject(chunkError));
      expect(reload).not.toHaveBeenCalled();
      expect(screen.getByText("This page couldn't be loaded")).toBeInTheDocument();
    });
  });

  it("does not reload if it cannot remember having done so", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("denied");
    });
    await renderLazy(() => Promise.reject(chunkError));
    expect(reload).not.toHaveBeenCalled();
  });

  it("recognises each browser's wording", async () => {
    const { isChunkLoadError } = await import("./lazyWithReload");
    for (const message of [
      "Failed to fetch dynamically imported module: https://x/a.js",
      "error loading dynamically imported module: https://x/a.js",
      "Importing a module script failed.",
      "Unable to preload CSS for /assets/a.css",
    ]) {
      expect(isChunkLoadError(message)).toBe(true);
    }
    expect(isChunkLoadError("x is undefined")).toBe(false);
    expect(isChunkLoadError(undefined)).toBe(false);
  });
});

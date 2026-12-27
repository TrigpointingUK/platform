import { Suspense } from "react";
import { act, render, screen } from "@testing-library/react";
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

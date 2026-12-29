import { createElement, lazy, type ComponentType } from "react";

const LAST_RELOAD_KEY = "chunkLastReload";
const MIN_RELOAD_INTERVAL_MS = 5 * 60 * 1000;

// Each browser words a failed import() differently; the last is Vite's own.
const CHUNK_ERROR_MESSAGES = [
  "Failed to fetch dynamically imported module",
  "error loading dynamically imported module",
  "Importing a module script failed",
  "Unable to preload CSS",
];

export function isChunkLoadError(message = ""): boolean {
  return CHUNK_ERROR_MESSAGES.some((text) => message.includes(text));
}

/** Allow one reload per tab every few minutes, so a persistent fault can't loop. */
function claimReload(): boolean {
  try {
    const last = Number(sessionStorage.getItem(LAST_RELOAD_KEY));
    if (Date.now() - last < MIN_RELOAD_INTERVAL_MS) return false;
    sessionStorage.setItem(LAST_RELOAD_KEY, String(Date.now()));
    return true;
  } catch {
    return false; // Without storage there is nothing to stop a loop
  }
}

/** Reloading without a connection would swap the app for the browser's error page. */
async function siteIsReachable(): Promise<boolean> {
  try {
    const response = await fetch("/", {
      method: "HEAD",
      cache: "no-store",
      redirect: "manual", // Staging redirects to sign in when its session expires
      signal: AbortSignal.timeout(10_000),
    });
    return response.ok || response.type === "opaqueredirect";
  } catch {
    return false;
  }
}

async function reloadOnce(): Promise<boolean> {
  if (!(await siteIsReachable()) || !claimReload()) return false;
  location.reload();
  return true;
}

let recovery: Promise<boolean> | undefined;

async function recover(error: unknown): Promise<never> {
  // Several chunks often fail together, so they share one attempt.
  recovery ??= reloadOnce();
  // Stay pending while the page reloads, which keeps the loading state on screen.
  if (await recovery) return new Promise<never>(() => {});
  recovery = undefined;
  throw error;
}

/**
 * React.lazy, but reload the page once if the chunk can't be loaded. That is
 * usually because the site was updated while the page was open.
 */
export function lazyWithReload<P extends object>(
  load: () => Promise<{ default: ComponentType<P> }>,
): ComponentType<P> {
  const start = (attempt: typeof load) =>
    lazy(async () => {
      const { pathname } = location;
      try {
        return await attempt().catch(recover);
      } catch (error) {
        // React.lazy remembers a failure for good. If the visitor has moved on,
        // nobody has seen this one, so try to recover again on their next visit.
        // Don't repeat the import: Vite would skip the stylesheet that failed.
        if (location.pathname !== pathname) Chunk = start(() => Promise.reject(error));
        throw error;
      }
    });
  let Chunk = start(load);
  return function LazyWithReload(props: P) {
    return createElement(Chunk as ComponentType<P>, props);
  };
}

/**
 * Route properties that load a page's code on demand through React Router.
 *
 * On a visitor's first page this avoids React.lazy, because React keeps a
 * Suspense fallback up for at least 300 ms and the page can't request its data
 * until then. If the code can't be loaded, the navigation still finishes, so
 * that lazyWithReload recovers at the new address and not the previous page's.
 * That needs a Suspense boundary above the route.
 */
export function lazyRoute(load: () => Promise<{ default: ComponentType }>) {
  return {
    lazy: async () => {
      try {
        return { Component: (await load()).default };
      } catch (error) {
        return { Component: lazyWithReload<object>(() => Promise.reject(error)) };
      }
    },
  };
}

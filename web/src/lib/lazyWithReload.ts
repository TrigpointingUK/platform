import { lazy } from "react";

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
export const lazyWithReload: typeof lazy = (load) => lazy(() => load().catch(recover));

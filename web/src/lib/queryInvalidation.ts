import type { QueryClient, QueryKey } from "@tanstack/react-query";

/**
 * Query key prefixes for everything that can show a photo: the trig page
 * (details, logs, photos), log pages, "your logs", photo albums and user pages.
 *
 * The prefixes are deliberately broad. Invalidating refetches only the queries
 * on screen and marks the rest stale, so matching too much costs little, while
 * a key that matches nothing leaves pages stale until a manual refresh (as
 * ["logs", { trigId }] did: no query has ever used that shape).
 */
const PHOTO_QUERY_PREFIXES: QueryKey[] = [
  ["photo"],
  ["photos"],
  ["logPhotos"],
  ["log"],
  ["logs"],
  ["trig"],
  ["user"],
];

/** A log also changes counts, logged status on maps and lists, and site stats. */
const LOG_QUERY_PREFIXES: QueryKey[] = [
  ...PHOTO_QUERY_PREFIXES,
  ["trigs"],
  ["user-log-status"],
  ["siteStats"],
];

function invalidateAll(queryClient: QueryClient, prefixes: QueryKey[]): void {
  for (const queryKey of prefixes) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

/** Call after a photo is uploaded, edited, rotated or deleted. */
export function invalidatePhotoQueries(queryClient: QueryClient): void {
  invalidateAll(queryClient, PHOTO_QUERY_PREFIXES);
}

/** Call after a log is created, published, edited or deleted. */
export function invalidateLogQueries(queryClient: QueryClient): void {
  invalidateAll(queryClient, LOG_QUERY_PREFIXES);
}

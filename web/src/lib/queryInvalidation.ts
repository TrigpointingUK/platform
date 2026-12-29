import type { InfiniteData, Query, QueryClient, QueryKey } from "@tanstack/react-query";
import type { Photo } from "./api";

/**
 * Query key prefixes for everything that can show a photo, apart from the photo
 * album: the trig page (details, logs, photos), log pages, "your logs" and user
 * pages.
 *
 * The prefixes are deliberately broad. Invalidating refetches only the queries
 * on screen and marks the rest stale, so matching too much costs little, while
 * a key that matches nothing leaves pages stale until a manual refresh (as
 * ["logs", { trigId }] did: no query has ever used that shape).
 */
const PHOTO_QUERY_PREFIXES: QueryKey[] = [
  ["photo"],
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

/** The photo album (see useInfinitePhotos). */
const PHOTO_ALBUM_KEY: QueryKey = ["photos", "infinite"];

/** The album, and the photo pages of a trig or user: lists loaded page by page. */
function isPagedPhotoList({ queryKey }: Query): boolean {
  return (
    (queryKey[0] === PHOTO_ALBUM_KEY[0] && queryKey[1] === PHOTO_ALBUM_KEY[1]) ||
    ((queryKey[0] === "trig" || queryKey[0] === "user") && queryKey[2] === "photos")
  );
}

function invalidateAll(queryClient: QueryClient, prefixes: QueryKey[]): void {
  for (const queryKey of prefixes) {
    void queryClient.invalidateQueries({ queryKey });
  }
  // The album is never refetched while open, so start it afresh next time
  queryClient.removeQueries({ queryKey: PHOTO_ALBUM_KEY, type: "inactive" });
}

/**
 * Call after a photo is uploaded, edited or deleted. For a rotation use
 * `updateRotatedPhoto`, which leaves lists of photos as they are.
 */
export function invalidatePhotoQueries(queryClient: QueryClient): void {
  invalidateAll(queryClient, PHOTO_QUERY_PREFIXES);
}

/** Call after a log is created, published, edited or deleted. */
export function invalidateLogQueries(queryClient: QueryClient): void {
  invalidateAll(queryClient, LOG_QUERY_PREFIXES);
}

/**
 * Call after a photo is rotated, with the photo the API returned.
 *
 * Paged photo lists can have dozens of pages loaded, and refetching sends a
 * request for each, so the photo is updated in them instead. Await this before
 * dropping any temporary rotation, or the old image shows briefly.
 */
export async function updateRotatedPhoto(
  queryClient: QueryClient,
  rotated: Photo
): Promise<void> {
  const loadedList = (query: Query) =>
    isPagedPhotoList(query) && query.state.data !== undefined;

  // A page being fetched would be added to the list as it was when the fetch
  // began, undoing the update. The list asks for the page again.
  await queryClient.cancelQueries({ predicate: loadedList });

  queryClient.setQueriesData<InfiniteData<{ items: Photo[] }>>(
    { predicate: loadedList },
    (data) =>
      data && {
        ...data,
        pages: data.pages.map((page) =>
          page.items.some((photo) => photo.id === rotated.id)
            ? {
                ...page,
                items: page.items.map((photo) =>
                  photo.id === rotated.id
                    ? {
                        ...photo,
                        photo_url: rotated.photo_url,
                        icon_url: rotated.icon_url,
                        width: rotated.width,
                        height: rotated.height,
                        icon_width: rotated.icon_width,
                        icon_height: rotated.icon_height,
                      }
                    : photo
                ),
              }
            : page
        ),
      }
  );

  for (const queryKey of PHOTO_QUERY_PREFIXES) {
    void queryClient.invalidateQueries({
      queryKey,
      predicate: (query) => !isPagedPhotoList(query),
    });
  }
}

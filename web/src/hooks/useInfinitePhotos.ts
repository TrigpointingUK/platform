import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import {
  addViewedRange,
  getViewedRanges,
  isPhotoViewed,
  skipViewedRanges,
  type PhotoRange,
} from "../lib/photoHistory";
import { Photo } from "../lib/api";

const PAGE_SIZE = 24;

/** How long a page is loaded before its photos count as seen. */
const VIEWED_AFTER_MS = 2000;

/** Where a page starts, and the history it is filtered by. */
interface PhotoCursor {
  /** Load photos with a lower ID than this, or the newest if null. */
  beforeId: number | null;
  /**
   * Photos already seen when the album was opened, or null to read them now.
   * Passed from page to page so that photos seen during this visit, which are
   * added to the history as it goes, don't disappear from later pages.
   */
  viewed: PhotoRange[] | null;
}

export interface PhotoAlbumPage {
  items: Photo[];
  /** IDs this page covers, including any photos filtered out as seen. */
  range: PhotoRange | null;
  next: PhotoCursor | null;
}

export type PhotoViewMode = 'unseen' | 'all';

interface UseInfinitePhotosOptions {
  mode?: PhotoViewMode;
}

/**
 * The photo album, newest first.
 *
 * Loaded pages are never refetched: in 'unseen' mode that would replace every
 * photo on screen with ones not seen yet, and it costs a request per page. A
 * rotated photo is updated in place by `updateRotatedPhoto`, and the album
 * starts afresh when it is reset or has been closed for `gcTime`.
 */
export function useInfinitePhotos(options: UseInfinitePhotosOptions = {}) {
  const { mode = 'unseen' } = options;

  const query = useInfiniteQuery({
    queryKey: ["photos", "infinite", mode],
    queryFn: async ({ pageParam, signal }): Promise<PhotoAlbumPage> => {
      const apiBase = import.meta.env.VITE_API_BASE as string;
      const cursor = pageParam.beforeId === null ? "" : `&before_id=${pageParam.beforeId}`;
      const response = await fetch(
        `${apiBase}/v1/photos?limit=${PAGE_SIZE}&include_total=false${cursor}`,
        { signal }
      );
      if (!response.ok) {
        throw new Error("Failed to fetch photos");
      }
      const data = await response.json();
      const photos: Photo[] = data.items || [];
      const nextBeforeId: number | null = data.pagination?.next_before_id ?? null;
      const viewed = pageParam.viewed ?? (mode === 'unseen' ? getViewedRanges() : []);
      const ids = photos.map((photo) => photo.id);

      return {
        items:
          mode === 'unseen'
            ? photos.filter((photo) => !isPhotoViewed(photo.id, viewed))
            : photos,
        range: ids.length > 0 ? { min: Math.min(...ids), max: Math.max(...ids) } : null,
        next:
          nextBeforeId === null
            ? null
            : { beforeId: skipViewedRanges(nextBeforeId, viewed), viewed },
      };
    },
    initialPageParam: { beforeId: null, viewed: null } as PhotoCursor,
    getNextPageParam: (lastPage) => lastPage.next,
    staleTime: Infinity,
    // Long enough to look at a photo, log or trig and come back to the same place
    gcTime: 30 * 60 * 1000,
  });

  // Record each page as seen once it has been loaded for a moment
  const pages = query.data?.pages;
  const scheduledRef = useRef(new WeakSet<PhotoRange>());
  const timersRef = useRef(new Set<ReturnType<typeof setTimeout>>());

  useEffect(() => {
    if (mode !== 'unseen') return;
    for (const { range } of pages ?? []) {
      if (!range || scheduledRef.current.has(range)) continue;
      scheduledRef.current.add(range);
      const timer = setTimeout(() => {
        timersRef.current.delete(timer);
        addViewedRange(range.min, range.max);
      }, VIEWED_AFTER_MS);
      timersRef.current.add(timer);
    }
  }, [pages, mode]);

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      timers.forEach(clearTimeout);
      timers.clear();
      scheduledRef.current = new WeakSet();
    };
  }, [mode]);

  return query;
}

import { useQuery, useInfiniteQuery } from "@tanstack/react-query";

// Types matching backend schemas
export interface LocationSearchResult {
  type: string;
  name: string;
  lat: number;
  lon: number;
  description?: string;
  id?: string;
  location?: string;
  category_code?: string;
}

export interface LogSearchResult {
  id: number;
  trig_id: number;
  trig_name?: string;
  trig_type_code?: string | null;
  trig_type_name?: string | null;
  trig_category_code?: string | null;
  trig_category_name?: string | null;
  trig_variant_name?: string | null;
  user_id: number;
  user_name?: string;
  date: string;
  time: string;
  condition: string;
  comment: string;
  score: number;
  comment_excerpt?: string;
}

export interface SearchCategoryResults<T> {
  total: number;
  items: T[];
  has_more: boolean;
  query: string;
}

export interface UnifiedSearchResults {
  query: string;
  trigpoints: SearchCategoryResults<LocationSearchResult>;
  station_numbers: SearchCategoryResults<LocationSearchResult>;
  places: SearchCategoryResults<LocationSearchResult>;
  users: SearchCategoryResults<LocationSearchResult>;
  postcodes: SearchCategoryResults<LocationSearchResult>;
  coordinates: SearchCategoryResults<LocationSearchResult>;
  log_substring: SearchCategoryResults<LogSearchResult>;
  log_regex: SearchCategoryResults<LogSearchResult>;
}

const API_BASE = import.meta.env.VITE_API_BASE as string;
const PAGE_SIZE = 20;

/**
 * Fetch the first page of every category except log regex.
 */
export function useUnifiedSearch(query: string) {
  return useQuery<UnifiedSearchResults>({
    queryKey: ["search", "unified", query],
    queryFn: async () => {
      if (!query || query.length < 2) {
        throw new Error("Query must be at least 2 characters");
      }
      const response = await fetch(
        `${API_BASE}/v1/locations/search/all?q=${encodeURIComponent(query)}&limit=${PAGE_SIZE}&include_log_regex=false`
      );
      if (!response.ok) {
        throw new Error("Failed to search");
      }
      return response.json();
    },
    enabled: query.length >= 2,
    staleTime: 5 * 60 * 1000, // 5 minutes
  });
}

type SearchCategory =
  | "trigpoints"
  | "station-numbers"
  | "places"
  | "users"
  | "postcodes"
  | "logs/substring"
  | "logs/regex";

function useCategoryPages<T>(
  category: SearchCategory,
  query: string,
  firstSkip: number,
  enabled: boolean
) {
  return useInfiniteQuery({
    queryKey: ["search", category, query],
    queryFn: async ({ pageParam }): Promise<SearchCategoryResults<T>> => {
      const response = await fetch(
        `${API_BASE}/v1/locations/search/${category}?q=${encodeURIComponent(
          query
        )}&skip=${pageParam}&limit=${PAGE_SIZE}`
      );
      if (!response.ok) {
        throw new Error(`Failed to search ${category}`);
      }
      return response.json();
    },
    getNextPageParam: (lastPage, _pages, lastSkip) =>
      lastPage.has_more ? lastSkip + lastPage.items.length : undefined,
    enabled,
    staleTime: 5 * 60 * 1000, // 5 minutes
    initialPageParam: firstSkip,
  });
}

/**
 * Results for one category: the first page comes from useUnifiedSearch, and
 * later pages are only fetched when fetchNextPage is called.
 */
export function useCategoryResults<T>(
  category: Exclude<SearchCategory, "logs/regex">,
  query: string,
  firstPage: SearchCategoryResults<T> | undefined
) {
  const more = useCategoryPages<T>(
    category,
    query,
    firstPage?.items.length ?? 0,
    false
  );
  const pages = more.data?.pages ?? [];

  return {
    total: firstPage?.total ?? 0,
    items: [...(firstPage?.items ?? []), ...pages.flatMap((page) => page.items)],
    hasMore: pages.length > 0 ? more.hasNextPage : (firstPage?.has_more ?? false),
    fetchNextPage: more.fetchNextPage,
    isFetchingMore: more.isFetching,
  };
}

/**
 * Regex search of the logs, only sent if the query has regex characters.
 *
 * It's separate from useUnifiedSearch because a complicated pattern can take
 * several seconds, which would hold up every other category.
 */
export function useLogRegexSearch(query: string, enabled: boolean) {
  const search = useCategoryPages<LogSearchResult>(
    "logs/regex",
    query,
    0,
    enabled && query.length >= 2 && /[.*+?^${}()|[\]\\]/.test(query)
  );
  const pages = search.data?.pages ?? [];

  return {
    total: pages[0]?.total ?? 0,
    items: pages.flatMap((page) => page.items),
    hasMore: search.hasNextPage,
    fetchNextPage: search.fetchNextPage,
    isLoading: search.isLoading,
    isFetchingMore: search.isFetchingNextPage,
  };
}

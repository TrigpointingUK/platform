import { useInfiniteQuery } from "@tanstack/react-query";
import { useAuth0 } from "@auth0/auth0-react";
import { authenticatedFetch, Photo } from "../lib/api";

// Format date as YYYY-MM-DD in local timezone (not UTC)
function formatLocalDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export interface Log {
  id: number;
  trig_id: number;
  user_id: number;
  trig_name?: string;
  user_name?: string;
  trig_lat?: number | null;
  trig_lon?: number | null;
  trig_condition?: string | null;
  date: string;
  time: string;
  condition: string;
  comment: string;
  score: number;
  photos?: Photo[];
  distance_km?: number | null;
}

interface LogsResponse {
  items: Log[];
  pagination: {
    total: number | null; // null on pages after the first
    limit: number;
    offset: number;
    has_more: boolean;
  };
  links: {
    self: string;
    next: string | null;
    prev: string | null;
  };
}

export interface UseInfiniteLogsOptions {
  lat?: number;
  lon?: number;
  maxKm?: number;
  groupCodes?: string[];
  areaId?: number;
  userId?: number;
  showLogged?: boolean; // Show logs for trigpoints logged by user (default: true)
  showNotLogged?: boolean; // Show logs for trigpoints not logged by user (default: true)
  fromDate?: Date; // Filter logs from this date
  toDate?: Date; // Filter logs to this date
}

export function useInfiniteLogs(options: UseInfiniteLogsOptions = {}) {
  const {
    lat,
    lon,
    maxKm,
    groupCodes,
    areaId,
    userId,
    showLogged = true,
    showNotLogged = true,
    fromDate,
    toDate,
  } = options;

  const {
    getAccessTokenSilently,
    isAuthenticated,
    isLoading: authLoading,
  } = useAuth0();

  // The found/not-found filters are relative to the signed-in user, so those
  // requests must carry a token or the API ignores them. Other requests stay
  // anonymous so they keep sharing the API's response cache.
  const usesFoundFilter = !showLogged || !showNotLogged;
  const sendToken = usesFoundFilter && isAuthenticated;

  // Check if any filters are active (for query key and enabled logic)
  const hasFilters =
    lat !== undefined ||
    lon !== undefined ||
    maxKm !== undefined ||
    (groupCodes !== undefined && groupCodes.length > 0) ||
    areaId !== undefined ||
    userId !== undefined ||
    !showLogged ||
    !showNotLogged ||
    fromDate !== undefined ||
    toDate !== undefined;

  return useInfiniteQuery<LogsResponse>({
    queryKey: [
      "logs",
      "infinite",
      lat,
      lon,
      maxKm,
      groupCodes,
      areaId,
      userId,
      showLogged,
      showNotLogged,
      fromDate ? formatLocalDate(fromDate) : undefined,
      toDate ? formatLocalDate(toDate) : undefined,
      sendToken,
    ],
    // Wait for Auth0 before a found filter request, or it goes out anonymous
    enabled: !(usesFoundFilter && authLoading),
    queryFn: async ({ pageParam = 0 }) => {
      const apiBase = import.meta.env.VITE_API_BASE as string;
      const params = new URLSearchParams();

      params.append("limit", "20");
      params.append("skip", String(pageParam));
      params.append("include", "photos");
      // Only the first page's total is shown, and counting is slow
      if (pageParam !== 0) {
        params.append("include_total", "false");
      }

      if (lat !== undefined) {
        params.append("lat", lat.toString());
      }
      if (lon !== undefined) {
        params.append("lon", lon.toString());
      }
      if (maxKm !== undefined) {
        params.append("max_km", maxKm.toString());
      }
      if (groupCodes && groupCodes.length > 0) {
        params.append("groups", groupCodes.join(","));
      }
      if (areaId !== undefined) {
        params.append("area_id", areaId.toString());
      }
      if (userId !== undefined) {
        params.append("user_id", userId.toString());
      }
      // Log filter: showLogged=false means exclude found, showNotLogged=false means only found
      if (!showLogged) {
        params.append("exclude_found", "true");
      }
      if (!showNotLogged) {
        params.append("only_found", "true");
      }
      // Date range filters
      if (fromDate !== undefined) {
        params.append("from_date", formatLocalDate(fromDate));
      }
      if (toDate !== undefined) {
        params.append("to_date", formatLocalDate(toDate));
      }

      const url = `${apiBase}/v1/logs?${params.toString()}`;
      const response = sendToken
        ? await authenticatedFetch(url, {}, getAccessTokenSilently)
        : await fetch(url);
      if (!response.ok) {
        throw new Error("Failed to fetch logs");
      }
      return response.json();
    },
    initialPageParam: 0,
    getNextPageParam: (lastPage) => {
      return lastPage.pagination.has_more
        ? lastPage.pagination.offset + lastPage.pagination.limit
        : null;
    },
    staleTime: hasFilters ? 10 * 60 * 1000 : 5 * 60 * 1000, // 10 min with filters, 5 min without
  });
}

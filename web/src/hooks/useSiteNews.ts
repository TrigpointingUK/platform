import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth0 } from "@auth0/auth0-react";
import {
  authenticatedGet,
  authenticatedPost,
  fetchSiteNews,
  type SiteNewsItem,
} from "../lib/api";
import { ukToday } from "../lib/newsFormat";
import {
  SIGNED_OUT,
  claimSignedOutDismissals,
  dismiss,
  dismissalsFor,
  getDismissalsSnapshot,
  loadNews,
  markSynced,
  saveNews,
  subscribeToDismissals,
} from "../lib/newsStorage";
import { useNewsPreview } from "./useNewsPreview";

const DISMISSALS_URL = `${import.meta.env.VITE_API_BASE as string}/v1/news/dismissals`;

/** The most IDs the API accepts at once */
const MAX_IDS = 100;

interface DismissalsResponse {
  news_ids: number[];
}

/** Prefix of every site news query. (The old card uses "news".) */
export const SITE_NEWS_KEY = ["site-news"];

function useDismissals() {
  const { user, isAuthenticated, isLoading } = useAuth0();
  const member = isAuthenticated ? user?.sub : undefined;
  const account = member ?? SIGNED_OUT;
  const snapshot = useSyncExternalStore(subscribeToDismissals, getDismissalsSnapshot);
  const stored = useMemo(() => dismissalsFor(snapshot, account), [snapshot, account]);
  return { member, account, stored, isLoading };
}

/**
 * Current news the visitor hasn't dismissed, newest first.
 *
 * Every page asks for this, so it avoids requests: news is kept in the browser
 * for 15 minutes, and a member's dismissals are only fetched while something
 * looks unread. `unread` stays empty until those are known, so that items
 * dismissed on another device don't flash up.
 */
export function useSiteNews(): {
  unread: SiteNewsItem[];
  dismiss: (ids: number[]) => void;
} {
  const { enabled } = useNewsPreview();
  const { getAccessTokenSilently } = useAuth0();
  const { member, account, stored, isLoading } = useDismissals();

  const { data: news } = useQuery({
    queryKey: [...SITE_NEWS_KEY, "current"],
    enabled,
    queryFn: async () => {
      const items = await fetchSiteNews();
      saveNews(items);
      return items;
    },
    initialData: () => loadNews()?.items,
    initialDataUpdatedAt: () => loadNews()?.fetchedAt,
    staleTime: 15 * 60 * 1000,
  });

  const candidates = useMemo(() => {
    if (!enabled || isLoading || !news) return [];
    const today = ukToday();
    return news.filter(
      (item) =>
        // The stored copy may be old
        (item.expires_on === null || item.expires_on >= today) &&
        !stored.dismissed.includes(item.id)
    );
  }, [enabled, isLoading, news, stored]);

  const { data: known, isError } = useQuery({
    queryKey: [...SITE_NEWS_KEY, "dismissals", member],
    enabled: member !== undefined && candidates.length > 0,
    queryFn: async () => {
      const { news_ids } = await authenticatedGet<DismissalsResponse>(
        DISMISSALS_URL,
        getAccessTokenSilently
      );
      markSynced(account, news_ids);
      return news_ids;
    },
    retry: 1,
  });

  const unread = useMemo(() => {
    if (member !== undefined && !known && !isError) return [];
    return candidates.filter((item) => !known?.includes(item.id));
  }, [candidates, member, known, isError]);

  return { unread, dismiss: (ids) => dismiss(account, ids) };
}

/**
 * Tell the API about dismissals it doesn't have yet, including any made before
 * signing in. Use this once per page. If a request fails, the dismissals are
 * sent again when the next page loads.
 */
export function useSyncNewsDismissals(): void {
  const { enabled } = useNewsPreview();
  const { getAccessTokenSilently } = useAuth0();
  const { member, stored } = useDismissals();
  const sent = useRef(new Set<number>());

  useEffect(() => {
    if (enabled && member) claimSignedOutDismissals(member);
  }, [enabled, member]);

  useEffect(() => {
    if (!enabled || !member) return;
    const ids = stored.pending.filter((id) => !sent.current.has(id)).slice(0, MAX_IDS);
    if (ids.length === 0) return;

    ids.forEach((id) => sent.current.add(id));
    authenticatedPost<DismissalsResponse>(
      DISMISSALS_URL,
      { news_ids: ids },
      getAccessTokenSilently
    ).then(
      () => markSynced(member, ids),
      (error) => console.warn("Couldn't save dismissed news; will retry later", error)
    );
  }, [enabled, member, stored, getAccessTokenSilently]);
}

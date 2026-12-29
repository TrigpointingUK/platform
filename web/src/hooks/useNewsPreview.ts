import { useAuth0 } from "@auth0/auth0-react";
import { useCurrentUser } from "./useCurrentUser";

/** The only member shown the new site news while it's on trial */
const TRIAL_USER_ID = 1;

/**
 * Whether to show the new site news (header bell, home page strip, /news and
 * /admin/news). Everyone else keeps the card fed by /news.yaml.
 *
 * To launch it, remove this hook and its checks, `NewsPreviewRoute`, the old
 * `NewsSection` in Home and `useNews`.
 */
export function useNewsPreview(): { enabled: boolean; isLoading: boolean } {
  const { isAuthenticated, isLoading } = useAuth0();
  const { data, isPending } = useCurrentUser();

  return {
    enabled: isAuthenticated && data?.id === TRIAL_USER_ID,
    isLoading: isLoading || (isAuthenticated && isPending),
  };
}

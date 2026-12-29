import { useQuery } from "@tanstack/react-query";
import { useAuth0 } from "@auth0/auth0-react";
import { authenticatedGet, authenticatedPatch, type GetAccessTokenSilently } from "../lib/api";

const API_BASE = import.meta.env.VITE_API_BASE as string;

interface TypeCount {
  type_code: string;
  type_name: string;
  count: number;
}

interface CategoryTypeBreakdown {
  category_code: string;
  category_name: string;
  sort_order: number;
  types: TypeCount[];
}

interface UserBreakdown {
  by_current_use: Record<string, number>;
  by_historic_use: Record<string, number>;
  by_type: CategoryTypeBreakdown[];
  by_condition: Record<string, number>;
}

interface UserStats {
  total_logs: number;
  total_trigs_logged: number;
  total_photos: number;
}

// Map link preference options
export type MapLinkOption = 
  | 'trigpointinguk'
  | 'streetmap'
  | 'osi_map'  // Ordnance Survey Ireland (for Irish Grid points)
  | 'google_satellite'
  | 'openstreetmap';

interface UIPrefs {
  distance_ind?: string;
  show_trig_condition?: boolean;
  map_link_gridref?: MapLinkOption;
  map_link_wgs?: MapLinkOption;
  map_link_thumbnail?: MapLinkOption;
  default_categories?: string[]; // List of trig_category.code values (e.g., ["PILLAR", "FBM"])
}

interface UserPrefs {
  distance_ind: string;
  public_ind: string;
  online_map_type: string;
  online_map_type2: string;
  email: string;
  email_valid: string;
  archive_frequency?: string;
  archive_format?: string;
  ui_prefs?: UIPrefs;
}

export interface UserProfile {
  id: number;
  name: string;
  firstname: string;
  surname: string;
  homepage: string | null;
  about: string;
  has_avatar: boolean;
  member_since: string | null;
  auth0_user_id?: string;
  roles?: string[];
  stats?: UserStats;
  breakdown?: UserBreakdown;
  prefs?: UserPrefs;
}

/** Cache key for the signed-in member, so that no account sees another's profile. */
export const myProfileKey = (sub: string | undefined) => ["user", "profile", "me", sub];

/**
 * A member's public profile, or the signed-in member's own with "me".
 *
 * Nearly every page needs "me" for its preferences, so that leaves out the
 * statistics, which are slow to count. Pages showing them pass `stats: true`.
 * Other members' profiles always include them.
 */
export function useUserProfile(
  userId: string | number,
  { stats = false }: { stats?: boolean } = {},
) {
  const { getAccessTokenSilently, isAuthenticated, isLoading, user } = useAuth0();
  
  // Only fetch "me" profile if authenticated and Auth0 has finished loading
  const isMeQuery = userId === "me";
  const shouldFetch = !isMeQuery || (isAuthenticated && !isLoading);
  
  return useQuery<UserProfile>({
    queryKey: isMeQuery
      ? [...myProfileKey(user?.sub), ...(stats ? ["stats"] : [])]
      : ["user", "profile", userId],
    enabled: shouldFetch,
    queryFn: async () => {
      // Include prefs (email) when fetching own profile
      const includes = !isMeQuery
        ? "stats,breakdown"
        : stats
          ? "stats,breakdown,prefs"
          : "prefs";
      
      const url = `${API_BASE}/v1/users/${userId}?include=${includes}`;
      
      // Use authenticated fetch for own profile, regular fetch for others
      if (isMeQuery) {
        if (!isAuthenticated) {
          throw new Error("Not authenticated - please log in");
        }
        
        return authenticatedGet<UserProfile>(url, getAccessTokenSilently);
      }
      
      // Public profile - no auth needed
      const response = await fetch(url);
      if (!response.ok) {
        throw new Error("Failed to fetch user profile");
      }
      return response.json();
    },
    retry: false, // Don't retry if token fails
  });
}

export async function updateUserProfile(
  fields: Partial<UserProfile>,
  getAccessTokenSilently: GetAccessTokenSilently
): Promise<void> {
  // Use authenticatedPatch which handles 401 retry automatically
  await authenticatedPatch<void>(
    `${API_BASE}/v1/users/me`,
    fields,
    getAccessTokenSilently
  );
}


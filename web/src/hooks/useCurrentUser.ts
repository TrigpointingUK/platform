import { useUserProfile } from "./useUserProfile";

/** The signed-in member. Shares one request with useUserProfile("me"). */
export function useCurrentUser() {
  return useUserProfile("me");
}

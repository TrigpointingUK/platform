import { useMutation, useQueryClient } from "@tanstack/react-query";
import { invalidateLogQueries } from "../lib/queryInvalidation";
import { useAuth0 } from "@auth0/auth0-react";
import { authenticatedPost, AuthenticationError, LogCreateInput, Log } from "../lib/api";

const API_BASE = import.meta.env.VITE_API_BASE as string;

/**
 * Hook to publish a draft log.
 *
 * This converts a draft log (status='D') to a published log (status='P')
 * by setting all the required fields from the payload.
 */
export function usePublishLog(logId: number) {
  const { getAccessTokenSilently, loginWithRedirect } = useAuth0();
  const queryClient = useQueryClient();

  return useMutation<Log, Error, LogCreateInput>({
    mutationFn: async (data: LogCreateInput) => {
      return authenticatedPost<Log>(
        `${API_BASE}/v1/logs/${logId}/publish`,
        data,
        getAccessTokenSilently
      );
    },
    onSuccess: () => {
      invalidateLogQueries(queryClient);
    },
    onError: (error) => {
      // Handle authentication errors by redirecting to login
      if (error instanceof AuthenticationError) {
        loginWithRedirect({
          appState: { returnTo: window.location.pathname },
        });
      }
    },
  });
}


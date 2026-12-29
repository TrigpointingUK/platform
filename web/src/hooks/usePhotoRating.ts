import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useAuth0 } from "@auth0/auth0-react";
import toast from "react-hot-toast";
import {
  authenticatedPut,
  authenticatedDelete,
} from "../lib/api";
import { fetchPhotoRating, type PhotoRating } from "../lib/photoRatings";

const API_BASE = import.meta.env.VITE_API_BASE as string;

export function usePhotoRating(photoId: number) {
  const queryClient = useQueryClient();
  const { getAccessTokenSilently, isAuthenticated } = useAuth0();

  const queryKey = ["photo-rating", photoId];

  const query = useQuery<PhotoRating>({
    queryKey,
    queryFn: async () => {
      const rating = await fetchPhotoRating(photoId);
      // Anonymous ratings never include the member's own score, so keep any we know
      const known = queryClient.getQueryData<PhotoRating>(queryKey)?.user_score;
      return { ...rating, user_score: known ?? null };
    },
    staleTime: 60_000,
  });

  const rateMutation = useMutation<PhotoRating, Error, number>({
    mutationFn: async (score: number) => {
      return authenticatedPut<PhotoRating>(
        `${API_BASE}/v1/photos/${photoId}/rating`,
        { score },
        getAccessTokenSilently
      );
    },
    onMutate: async (score) => {
      await queryClient.cancelQueries({ queryKey });
      const previous = queryClient.getQueryData<PhotoRating>(queryKey);
      if (previous) {
        queryClient.setQueryData<PhotoRating>(queryKey, {
          ...previous,
          user_score: score,
        });
      }
      return { previous };
    },
    onError: (_err, _score, context) => {
      if (context && typeof context === "object" && "previous" in context) {
        queryClient.setQueryData(queryKey, (context as { previous: PhotoRating }).previous);
      }
      toast.error("Failed to save rating");
    },
    onSuccess: (rating) => {
      queryClient.setQueryData<PhotoRating>(queryKey, rating);
    },
  });

  const deleteMutation = useMutation<PhotoRating, Error, void>({
    mutationFn: async () => {
      return authenticatedDelete<PhotoRating>(
        `${API_BASE}/v1/photos/${photoId}/rating`,
        getAccessTokenSilently
      );
    },
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey });
      const previous = queryClient.getQueryData<PhotoRating>(queryKey);
      if (previous) {
        queryClient.setQueryData<PhotoRating>(queryKey, {
          ...previous,
          user_score: null,
        });
      }
      return { previous };
    },
    onError: (_err, _vars, context) => {
      if (context && typeof context === "object" && "previous" in context) {
        queryClient.setQueryData(queryKey, (context as { previous: PhotoRating }).previous);
      }
      toast.error("Failed to remove rating");
    },
    onSuccess: (rating) => {
      queryClient.setQueryData<PhotoRating>(queryKey, rating);
    },
  });

  const rate = (score: number) => {
    if (!isAuthenticated) return;
    if (score === 0) {
      deleteMutation.mutate();
    } else {
      rateMutation.mutate(score);
    }
  };

  return {
    rating: query.data ?? null,
    isLoading: query.isLoading,
    rate,
    isRating: rateMutation.isPending || deleteMutation.isPending,
    isAuthenticated,
  };
}

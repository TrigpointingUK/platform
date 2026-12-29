import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { authenticatedDelete, authenticatedPut } from "../../lib/api";
import { fetchPhotoRating } from "../../lib/photoRatings";
import { usePhotoRating } from "../usePhotoRating";

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({ isAuthenticated: true, getAccessTokenSilently: vi.fn() }),
}));
vi.mock("../../lib/api", () => ({ authenticatedPut: vi.fn(), authenticatedDelete: vi.fn() }));
vi.mock("../../lib/photoRatings", () => ({ fetchPhotoRating: vi.fn() }));

const anonymous = { average_score: 4, vote_count: 1, user_score: null };

beforeEach(() => {
  vi.mocked(fetchPhotoRating).mockReset().mockResolvedValue(anonymous);
});

it("keeps the member's own score after rating and after a later refetch", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => usePhotoRating(7), { wrapper });
  await waitFor(() => expect(result.current.rating).toEqual(anonymous));

  const rated = { average_score: 6, vote_count: 2, user_score: 8 };
  vi.mocked(authenticatedPut).mockResolvedValue(rated);
  act(() => result.current.rate(8));
  await waitFor(() => expect(result.current.rating).toEqual(rated));
  expect(fetchPhotoRating).toHaveBeenCalledTimes(1);

  vi.mocked(fetchPhotoRating).mockResolvedValue({ ...rated, vote_count: 3, user_score: null });
  await act(() => client.invalidateQueries({ queryKey: ["photo-rating", 7] }));
  await waitFor(() => expect(result.current.rating).toEqual({ ...rated, vote_count: 3 }));

  vi.mocked(authenticatedDelete).mockResolvedValue(anonymous);
  act(() => result.current.rate(0));
  await waitFor(() => expect(result.current.rating).toEqual(anonymous));
});

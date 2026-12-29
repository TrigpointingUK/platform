import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { authenticatedGet } from "../../lib/api";
import { useCurrentUser } from "../useCurrentUser";
import { useUserProfile } from "../useUserProfile";

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({
    isAuthenticated: true,
    isLoading: false,
    getAccessTokenSilently: vi.fn(),
  }),
}));
vi.mock("../../lib/api", () => ({ authenticatedGet: vi.fn(), authenticatedPatch: vi.fn() }));

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={client}>{children}</QueryClientProvider>
);
let client: QueryClient;

beforeEach(() => {
  client = new QueryClient();
  vi.mocked(authenticatedGet).mockReset().mockResolvedValue({ id: 1 });
});

const requested = () =>
  vi.mocked(authenticatedGet).mock.calls.map(([url]) => String(url).split("/v1")[1]);

it("fetches the member once, without statistics, for every page and hook", async () => {
  const { result } = renderHook(() => [useCurrentUser(), useUserProfile("me")], { wrapper });
  await waitFor(() => expect(result.current.every((query) => query.isSuccess)).toBe(true));
  expect(requested()).toEqual(["/users/me?include=prefs"]);
});

it("adds statistics when a page asks for them", async () => {
  const { result } = renderHook(() => useUserProfile("me", { stats: true }), { wrapper });
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(requested()).toEqual(["/users/me?include=stats,breakdown,prefs"]);
});

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({
    getAccessTokenSilently: vi.fn().mockResolvedValue("token"),
    loginWithRedirect: vi.fn(),
  }),
}));

import { useUpdatePhoto, useUploadPhoto } from "../useLogPhotos";

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <QueryClientProvider
    client={new QueryClient({ defaultOptions: { mutations: { retryDelay: 0 } } })}
  >
    {children}
  </QueryClientProvider>
);

const photo = {
  file: new File(["x"], "photo.jpg", { type: "image/jpeg" }),
  caption: "Pillar",
  text_desc: "",
  type: "T",
  license: "Y",
};

describe("photo mutation retries", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const failWith = (status: number) =>
    fetchMock.mockImplementation(async () => new Response('{"detail":"No"}', { status }));

  it.each([
    [422, 1],
    [413, 1],
    [500, 2],
  ])("after a %i, sends the upload %i time(s) in all", async (status, sent) => {
    failWith(status);
    const { result } = renderHook(() => useUploadPhoto(1), { wrapper });

    await act(async () => {
      await expect(result.current.mutateAsync(photo)).rejects.toThrow(`HTTP ${status}`);
    });

    expect(fetchMock).toHaveBeenCalledTimes(sent);
  });

  it("does not resend an edit the API refused", async () => {
    failWith(422);
    const { result } = renderHook(() => useUpdatePhoto(), { wrapper });

    await act(async () => {
      await expect(
        result.current.mutateAsync({ photoId: 1, updates: { caption: "x" } })
      ).rejects.toThrow("HTTP 422");
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

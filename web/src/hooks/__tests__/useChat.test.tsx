import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";

const getAccessTokenSilently = vi.fn();

vi.mock("@auth0/auth0-react", () => ({
  useAuth0: () => ({ getAccessTokenSilently }),
}));

import { useChat } from "../useChat";

function sseResponse(body: string, status = 200): Response {
  return new Response(new TextEncoder().encode(body), {
    status,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("useChat", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    getAccessTokenSilently.mockReset();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends an admin-scoped bearer token", async () => {
    getAccessTokenSilently.mockResolvedValue("admin-token");
    fetchMock.mockResolvedValue(
      sseResponse('data: {"type":"text_delta","text":"Hello"}\n\n')
    );

    const { result } = renderHook(() => useChat());
    await act(async () => {
      await result.current.sendMessage("Hi");
    });

    const options = getAccessTokenSilently.mock.calls[0][0];
    expect(options.authorizationParams.scope).toContain("api:admin");
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>).Authorization).toBe(
      "Bearer admin-token"
    );
    expect(result.current.messages[1].content).toBe("Hello");
  });

  it("explains admin access is needed when the API refuses", async () => {
    getAccessTokenSilently.mockResolvedValue("member-token");
    fetchMock.mockResolvedValue(sseResponse("", 403));

    const { result } = renderHook(() => useChat());
    await act(async () => {
      await result.current.sendMessage("Hi");
    });

    expect(result.current.messages[1].content).toMatch(/admin access/);
  });

  it("does not call the API when no admin token is available", async () => {
    getAccessTokenSilently.mockRejectedValue(new Error("consent_required"));

    const { result } = renderHook(() => useChat());
    await act(async () => {
      await result.current.sendMessage("Hi");
    });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.messages[1].content).toMatch(/admin access/);
  });
});

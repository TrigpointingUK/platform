import { afterEach, describe, expect, it, vi } from "vitest";

const init = vi.hoisted(() => vi.fn());
vi.mock("@sentry/react", () => ({
  init,
  wrapCreateBrowserRouter: (create: unknown) => create,
  reactErrorHandler: vi.fn(),
  logger: { info: vi.fn() },
}));

describe("Sentry browser setup", () => {
  afterEach(() => {
    history.replaceState(null, "", "/");
    vi.unstubAllEnvs();
    vi.resetModules();
    init.mockClear();
  });

  it("keeps the default React handlers without a DSN", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "");
    const { rootErrorHandlers } = await import("./instrument");
    expect(rootErrorHandlers).toBeUndefined();
    expect(init).not.toHaveBeenCalled();
  });

  it.each(["/?code=example&state=test", "/android/uk.trigpointing.android/callback"])(
    "does not record credentials on %s",
    async (path) => {
      vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
      history.replaceState(null, "", path);
      await import("./instrument");
      expect(init).not.toHaveBeenCalled();
    },
  );

  it("restricts trace propagation and sampling on staging", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    vi.stubEnv("VITE_API_BASE", "https://api.trigpointing.me");
    vi.stubEnv("VITE_ENVIRONMENT", "staging");
    await import("./instrument");
    expect(init).toHaveBeenCalledWith(expect.objectContaining({
      environment: "staging",
      tracesSampleRate: 0.1,
      tracePropagationTargets: ["https://api.trigpointing.me/"],
      replaysSessionSampleRate: 0,
      dataCollection: expect.objectContaining({ urlQueryParams: false }),
    }));
  });
});

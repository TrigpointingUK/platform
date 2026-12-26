import { afterEach, describe, expect, it, vi } from "vitest";
import { suspectedUserAgent } from "../../res/sentry_bots.json";

const { init, replayIntegration, browserProfilingIntegration, count } = vi.hoisted(() => ({
  init: vi.fn(),
  replayIntegration: vi.fn(() => ({ name: "Replay" })),
  browserProfilingIntegration: vi.fn(),
  count: vi.fn(),
}));
vi.mock("@sentry/react", () => ({
  init,
  replayIntegration,
  replayCanvasIntegration: () => ({ name: "ReplayCanvas" }),
  browserProfilingIntegration,
  metrics: { count },
  reactRouterBrowserTracingIntegration: vi.fn(),
  wrapCreateBrowserRouter: (create: unknown) => create,
  reactErrorHandler: vi.fn(),
  logger: { info: vi.fn() },
}));

describe("Sentry browser setup", () => {
  afterEach(() => {
    history.replaceState(null, "", "/");
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.resetModules();
    vi.clearAllMocks();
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

  it("keeps the callback document unmonitored after Auth0 consumes the code", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    history.replaceState(null, "", "/?code=example&state=test");
    const { finishSentryLogin } = await import("./instrument");
    expect(init).not.toHaveBeenCalled();
    const reload = vi.fn();
    vi.stubGlobal("location", { pathname: "/", reload });
    finishSentryLogin();
    expect(document.location.search).toBe("");
    expect(reload).toHaveBeenCalledOnce();
    expect(init).not.toHaveBeenCalled();
  });

  it("records canvases alongside Replay while protecting form values and drafts", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    await import("./instrument");
    const integrations = init.mock.calls[0][0].integrations([]);
    expect(integrations).toEqual(expect.arrayContaining([
      { name: "Replay" },
      { name: "ReplayCanvas" },
    ]));
    expect(browserProfilingIntegration).toHaveBeenCalledOnce();
    expect(replayIntegration).toHaveBeenCalledWith(expect.objectContaining({
      stickySession: false,
      maskAllText: false,
      blockAllMedia: false,
      maskAllInputs: true,
      networkCaptureBodies: false,
      block: expect.arrayContaining(['[contenteditable="true"]']),
    }));
  });

  it("counts each page once by route template, without IDs or search strings", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    history.replaceState(null, "", "/trigs/123");
    const { createAppRouter } = await import("./instrument");
    const router = createAppRouter([{ path: "/trigs/:trigId" }]);
    try {
      await router.navigate("/trigs/123?q=private");
      await router.navigate("/trigs/456");
      expect(count.mock.calls).toEqual(Array(2).fill([
        "trigpointing.page_views", 1, { attributes: { route: "/trigs/:trigId" } },
      ]));
    } finally {
      router.dispose();
    }
  });

  it.each([
    [suspectedUserAgent, false, "suspected_crawler"],
    ["Mozilla/5.0 (compatible; Googlebot/2.1)", false, "known_crawler"],
    ["Mozilla/5.0 (compatible; ShapBot/0.1.0)", false, "known_crawler"],
    ["Mozilla/5.0 HeadlessChrome/143.0.7499.4", true, "headless_chrome"],
    ["Mozilla/5.0 Chrome/159.0.0.0", true, "webdriver"],
  ] as const)("separates %s from visitor performance", async (userAgent, webdriver, reason) => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    vi.stubGlobal("navigator", { userAgent, webdriver });
    const on = vi.fn();
    init.mockReturnValueOnce({ on });
    history.replaceState(null, "", "/profile/42");
    const { createAppRouter, rootErrorHandlers } = await import("./instrument");
    const options = init.mock.calls[0][0];
    expect(rootErrorHandlers).toBeDefined();
    expect(options.initialScope.tags).toEqual({ "bot.reason": reason });
    expect(options.tracesSampler({ parentSampled: true })).toBe(0);
    expect(options.profileSessionSampleRate).toBe(0);
    expect(options.replaysOnErrorSampleRate).toBe(0);
    options.integrations([]);
    expect(browserProfilingIntegration).not.toHaveBeenCalled();
    expect(replayIntegration).not.toHaveBeenCalled();
    if (reason === "webdriver") {
      const context = { sampled: "false" };
      expect(on).toHaveBeenCalledWith("createDsc", expect.any(Function));
      on.mock.calls[0][1](context);
      expect(context).toEqual({ sampled: "false", webdriver: "1" });
    } else {
      expect(on).not.toHaveBeenCalled();
    }
    const router = createAppRouter([{ path: "/profile/:userId" }]);
    try {
      await router.navigate("/profile/42?q=private");
      await router.navigate("/profile/55");
      expect(count.mock.calls).toEqual(Array(2).fill([
        "trigpointing.bot_page_views", 1,
        { attributes: { route: "/profile/:userId", "bot.reason": reason } },
      ]));
    } finally {
      router.dispose();
    }
  });

  it("keeps normal telemetry for a neighbouring Linux Chrome build", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    vi.stubEnv("VITE_ENVIRONMENT", "development");
    vi.stubGlobal("navigator", { userAgent: suspectedUserAgent.replace("7499.4", "7499.5") });
    await import("./instrument");
    const options = init.mock.calls[0][0];
    expect(options.initialScope).toBeUndefined();
    expect(options.tracesSampler).toBeUndefined();
    expect(options.tracesSampleRate).toBe(1);
  });

  it.each([
    ["staging", "https://api.trigpointing.me"],
    ["production", "https://api.trigpointing.uk"],
  ])("restricts trace propagation and sampling on %s", async (environment, apiBase) => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    vi.stubEnv("VITE_API_BASE", apiBase);
    vi.stubEnv("VITE_ENVIRONMENT", environment);
    vi.stubEnv("VITE_SENTRY_RELEASE", "test-release");
    await import("./instrument");
    expect(init).toHaveBeenCalledWith(expect.objectContaining({
      environment,
      release: "test-release",
      tracesSampleRate: 0.1,
      profileSessionSampleRate: 1,
      profileLifecycle: "trace",
      tracePropagationTargets: [apiBase + "/"],
      replaysSessionSampleRate: 0,
      replaysOnErrorSampleRate: 1,
      dataCollection: expect.objectContaining({ urlQueryParams: false }),
    }));
  });
});

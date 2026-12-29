import { afterEach, describe, expect, it, vi } from "vitest";
import { observedUserAgents, suspectedUserAgent } from "../../res/sentry_bots.json";

const { init, replayIntegration, browserProfilingIntegration, count } = vi.hoisted(() => ({
  init: vi.fn(),
  replayIntegration: vi.fn(() => ({ name: "Replay" })),
  browserProfilingIntegration: vi.fn(() => ({ name: "BrowserProfiling" })),
  count: vi.fn(),
}));
vi.mock("@sentry/react", () => ({
  init,
  setAttribute: vi.fn(),
  setTag: vi.fn(),
  replayIntegration,
  replayCanvasIntegration: () => ({ name: "ReplayCanvas" }),
  browserProfilingIntegration,
  metrics: { count },
  reactRouterBrowserTracingIntegration: () => ({ name: "BrowserTracing" }),
  wrapCreateBrowserRouter: (create: unknown) => create,
  reactErrorHandler: vi.fn(),
  logger: { info: vi.fn() },
}));

describe("Sentry browser setup", () => {
  afterEach(() => {
    vi.useRealTimers();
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

  it("keeps tracing without profiling or recording sessions or canvases on errors", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    await import("./instrument");
    const options = init.mock.calls[0][0];
    expect(options.integrations([])).toEqual([
      { name: "BrowserTracing" },
    ]);
    expect(options.replaysSessionSampleRate).toBe(0);
    expect(options.replaysOnErrorSampleRate).toBe(0);
    expect(replayIntegration).not.toHaveBeenCalled();
    expect(browserProfilingIntegration).not.toHaveBeenCalled();
    expect(options.profileSessionSampleRate).toBeUndefined();
  });

  it("counts each page once by route template, without IDs or search strings", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    history.replaceState(null, "", "/trigs/123");
    const { createAppRouter } = await import("./instrument");
    const router = createAppRouter([{ path: "/trigs/:trigId" }]);
    try {
      expect(count).not.toHaveBeenCalled();
      const { setVisitorType } = await import("./lib/sentryVisitor");
      setVisitorType("member");
      expect(count).toHaveBeenCalledOnce();
      await router.navigate("/trigs/123?q=private");
      await router.navigate("/trigs/456");
      expect(count.mock.calls).toEqual(Array(2).fill([
        "trigpointing.page_views", 1, { attributes: { route: "/trigs/:trigId" } },
      ]));
    } finally {
      router.dispose();
    }
  });

  it.each(["timeout", "pagehide"])("counts unresolved views once on %s", async (trigger) => {
    vi.useFakeTimers();
    const { countVisitorPageView, setVisitorType } = await import("./lib/sentryVisitor");
    countVisitorPageView("/map");
    if (trigger === "timeout") vi.advanceTimersByTime(5000);
    else window.dispatchEvent(new Event("pagehide"));
    expect(count).toHaveBeenCalledOnce();
    setVisitorType("anonymous");
    vi.runAllTimers();
    expect(count).toHaveBeenCalledOnce();
  });

  it.each(Object.entries(observedUserAgents))(
    "tags %s on errors and performance without changing sampling",
    async (reason, userAgent) => {
      vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
      vi.stubEnv("VITE_ENVIRONMENT", "production");
      vi.stubGlobal("navigator", { userAgent });
      const { createAppRouter } = await import("./instrument");
      const options = init.mock.calls[0][0];
      expect(options.initialScope).toEqual({
        tags: { "bot.reason": reason }, attributes: { "bot.reason": reason },
      });
      expect(options.tracesSampleRate).toBe(0.1);
      expect(options.tracesSampler).toBeUndefined();
      const { setVisitorType } = await import("./lib/sentryVisitor");
      setVisitorType("anonymous");
      const router = createAppRouter([{ path: "/" }]);
      expect(count).toHaveBeenCalledWith("trigpointing.page_views", 1, { attributes: { route: "/" } });
      router.dispose();
    },
  );

  it.each([
    [suspectedUserAgent, false, "suspected_crawler"],
    [observedUserAgents.suspected_linux_chrome_150, true, "webdriver"],
    ["Mozilla/5.0 (compatible; Googlebot/2.1)", false, "known_crawler"],
    ["Mozilla/5.0 (compatible; ShapBot/0.1.0)", false, "known_crawler"],
    ["Mozilla/5.0 HeadlessChrome/143.0.7499.4", true, "headless_chrome"],
    ["Mozilla/5.0 Chrome/159.0.0.0", true, "webdriver"],
  ] as const)("separates %s from visitor performance", async (userAgent, webdriver, reason) => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    vi.stubEnv("VITE_API_BASE", "https://api.trigpointing.uk");
    vi.stubGlobal("navigator", { userAgent, webdriver });
    const on = vi.fn();
    init.mockReturnValueOnce({ on });
    history.replaceState(null, "", "/profile/42");
    const { createAppRouter, rootErrorHandlers } = await import("./instrument");
    const options = init.mock.calls[0][0];
    expect(rootErrorHandlers).toBeDefined();
    expect(options.initialScope.tags).toEqual({ "bot.reason": reason });
    expect(options.tracesSampler({ parentSampled: true })).toBe(0);
    expect(options.replaysOnErrorSampleRate).toBe(0);
    const chunkError = {
      exception: {
        values: [
          { type: "TypeError", value: "Failed to fetch dynamically imported module: https://x/a.js" },
          { type: "React ErrorBoundary TypeError" },
        ],
      },
    };
    const otherError = { exception: { values: [{ type: "TypeError", value: "x is undefined" }] } };
    expect(options.beforeSend(chunkError)).toBeNull();
    expect(options.beforeSend(otherError)).toBe(otherError);
    options.integrations([]);
    expect(browserProfilingIntegration).not.toHaveBeenCalled();
    expect(replayIntegration).not.toHaveBeenCalled();
    if (reason === "webdriver") {
      // The API can only recognise these sessions from the headers
      expect(options.tracePropagationTargets).toEqual(["https://api.trigpointing.uk/"]);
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

  it.each([
    suspectedUserAgent.replace("7499.4", "7499.5"),
    observedUserAgents.suspected_linux_chrome_150.replace("150.", "151."),
    observedUserAgents.suspected_linux_chrome_152.replace("X11; Linux x86_64", "Windows NT 10.0"),
  ])("keeps normal telemetry for a neighbouring Chrome build %s", async (userAgent) => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    vi.stubEnv("VITE_ENVIRONMENT", "development");
    vi.stubGlobal("navigator", { userAgent });
    await import("./instrument");
    const options = init.mock.calls[0][0];
    expect(options.initialScope).toBeUndefined();
    const chunkError = { exception: { values: [{ value: "Importing a module script failed." }] } };
    expect(options.beforeSend(chunkError)).toBe(chunkError);
    expect(options.tracesSampler).toBeUndefined();
    expect(options.tracesSampleRate).toBe(1);
  });

  it("ignores CefSharp's own promise rejections but reports others", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    await import("./instrument");
    const { ignoreErrors } = init.mock.calls[0][0];
    const sentry = await vi.importActual<typeof import("@sentry/react")>("@sentry/react");
    const filter = sentry.eventFiltersIntegration({ ignoreErrors });
    const client = { getOptions: () => ({}) } as never;
    const rejection = (value: string) => ({
      type: undefined,
      exception: {
        values: [{
          type: "UnhandledRejection",
          value: `Non-Error promise rejection captured with value: ${value}`,
        }],
      },
    });
    const cefSharp = rejection("Object Not Found Matching Id:2, MethodName:update, ParamCount:4");
    const other = rejection("Object Not Found");
    expect(filter.processEvent?.(cefSharp, {}, client)).toBeNull();
    expect(filter.processEvent?.(other, {}, client)).toBe(other);
  });

  it("ignores a browser extension's lost tab but reports similar errors", async () => {
    vi.stubEnv("VITE_SENTRY_DSN", "https://test@example.invalid/1");
    await import("./instrument");
    const { ignoreErrors } = init.mock.calls[0][0];
    const sentry = await vi.importActual<typeof import("@sentry/react")>("@sentry/react");
    const filter = sentry.eventFiltersIntegration({ ignoreErrors });
    const client = { getOptions: () => ({}) } as never;
    const error = (value: string) => ({
      type: undefined,
      exception: { values: [{ type: "Error", value }] },
    });
    const extension = error("Invalid call to runtime.sendMessage(). Tab not found.");
    const other = error("Tab not found.");
    expect(filter.processEvent?.(extension, {}, client)).toBeNull();
    expect(filter.processEvent?.(other, {}, client)).toBe(other);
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
      replaysSessionSampleRate: 0,
      replaysOnErrorSampleRate: 0,
      dataCollection: expect.objectContaining({ urlQueryParams: false }),
    }));
    const [target, ...others] = init.mock.calls[0][0].tracePropagationTargets;
    expect(others).toEqual([]);
    for (const path of [
      "users/me", "users/me?include=prefs", "users/me/logged-trigs", "lists",
      "lists/default/trig-ids", "lists/membership?trig_ids=1", "admin/contact", "chat",
    ]) {
      expect(`${apiBase}/v1/${path}`).toMatch(target);
    }
    for (const url of [
      ...["photos?limit=24", "photos/ratings", "users/42", "users/melanie", "lists/7",
        "lists/7/items?skip=0", "stats/site"].map((path) => `${apiBase}/v1/${path}`),
      `https://other.example/?next=${apiBase}/v1/users/me`,
    ]) {
      expect(url).not.toMatch(target);
    }
  });
});

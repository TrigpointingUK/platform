import * as Sentry from "@sentry/react";
import { useEffect } from "react";
import {
  createBrowserRouter,
  createRoutesFromChildren,
  matchRoutes,
  useLocation,
  useNavigationType,
} from "react-router-dom";
import botRules from "../../res/sentry_bots.json";

// Telemetry only. Match the observed Linux browser exactly, never Chrome generally.
function detectBot({ userAgent, webdriver }: Navigator) {
  if (userAgent === botRules.suspectedUserAgent) return "suspected_crawler";
  const ua = userAgent.toLowerCase();
  if (ua.includes("headlesschrome/")) return "headless_chrome";
  if (botRules.crawlerTokens.some((token) => ua.includes(token.toLowerCase()))) {
    return "known_crawler";
  }
  return webdriver ? "webdriver" : undefined;
}

// Auth callbacks may contain credentials in the URL or a deep link.
const query = new URLSearchParams(location.search);
const isCallback = query.has("state") && (query.has("code") || query.has("error"));
const webDsn = !location.pathname.startsWith("/android/") && import.meta.env.VITE_SENTRY_DSN;
const dsn = !isCallback && webDsn;
export const sentryEnabled = Boolean(dsn);
const environment = import.meta.env.VITE_ENVIRONMENT || import.meta.env.MODE;
const apiBase = import.meta.env.VITE_API_BASE;
const botReason = dsn ? detectBot(navigator) : undefined;

if (dsn) {
  const client = Sentry.init({
    dsn,
    environment,
    release: import.meta.env.VITE_SENTRY_RELEASE || undefined,
    initialScope: botReason ? { tags: { "bot.reason": botReason } } : undefined,
    integrations: (defaults) => {
      const integrations = defaults.filter(({ name }) => name !== "Console");
      integrations.push(
        Sentry.reactRouterBrowserTracingIntegration({
          useEffect,
          useLocation,
          useNavigationType,
          createRoutesFromChildren,
          matchRoutes,
        }),
      );
      // Keep trace propagation to the API, without buffering bot recordings.
      if (botReason) return integrations;
      return [
        ...integrations,
        Sentry.browserProfilingIntegration(),
        Sentry.replayIntegration({
          // A full-page Auth0 logout must not carry the replay across accounts.
          stickySession: false,
          maskAllText: false,
          maskAllInputs: true,
          blockAllMedia: false,
          // Rich text editors render drafts as DOM text rather than input values.
          block: ['[contenteditable="true"]'],
          networkCaptureBodies: false,
        }),
        Sentry.replayCanvasIntegration(),
      ];
    },
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
    },
    // Override even an incoming sampled parent for automated traffic.
    ...(botReason
      ? { tracesSampler: () => 0 }
      : { tracesSampleRate: environment === "development" ? 1 : 0.1 }),
    profileLifecycle: "trace",
    profileSessionSampleRate: botReason ? 0 : 1,
    tracePropagationTargets: apiBase
      ? [new URL(apiBase, location.origin).origin + "/"]
      : [],
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: botReason ? 0 : 1,
  });
  if (botReason === "webdriver") {
    // The API can see the other signatures directly. Carry this browser-only
    // signal in the existing Sentry baggage on traced requests to our API.
    client?.on("createDsc", (context) => {
      Object.assign(context, { webdriver: "1" });
    });
  }
  if (environment === "development") {
    Sentry.logger.info("Web monitoring initialized");
  }
}

// Browser performance entries can retain the original URL even after replaceState.
// Start monitoring on a clean document once Auth0 has cached the session.
export function finishSentryLogin() {
  if (!webDsn || !isCallback || !query.has("code") || query.has("error")) return;
  history.replaceState(history.state, "", location.pathname);
  location.reload();
}

export function createAppRouter(...args: Parameters<typeof createBrowserRouter>) {
  if (!dsn) return createBrowserRouter(...args);

  const router = Sentry.wrapCreateBrowserRouter(createBrowserRouter)(...args);
  let lastPath: string | undefined;
  function recordView({ location, matches }: typeof router.state) {
    // Ignore revalidation, hash changes and edits to query parameters.
    if (location.pathname === lastPath) return;
    lastPath = location.pathname;
    const route = matches[matches.length - 1]?.route.path ?? "unknown";
    if (botReason) {
      Sentry.metrics.count("trigpointing.bot_page_views", 1, {
        attributes: { route, "bot.reason": botReason },
      });
    } else {
      Sentry.metrics.count("trigpointing.page_views", 1, { attributes: { route } });
    }
  }
  recordView(router.state);
  router.subscribe(recordView);
  return router;
}

export const rootErrorHandlers = dsn
  ? {
      onCaughtError: Sentry.reactErrorHandler(() => {
        Sentry.logger.warn("React error boundary displayed a fallback");
      }),
      onUncaughtError: Sentry.reactErrorHandler(console.error),
      onRecoverableError: Sentry.reactErrorHandler(console.error),
    }
  : undefined;

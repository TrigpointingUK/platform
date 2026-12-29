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
import { isChunkLoadError } from "./lib/lazyWithReload";
import { countVisitorPageView, setVisitorType } from "./lib/sentryVisitor";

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
const apiOrigin = apiBase && new URL(apiBase, location.origin).origin;
const botReason = dsn ? detectBot(navigator) : undefined;

if (dsn) {
  // Keep suspected signatures in the usual sample while we validate them.
  // A stronger signal (including WebDriver) still takes precedence.
  const reason = botReason ?? Object.entries(botRules.observedUserAgents)
    .find(([, agent]) => agent === navigator.userAgent)?.[0];
  const dimensions = reason ? { "bot.reason": reason } : undefined;
  const client = Sentry.init({
    dsn,
    environment,
    release: import.meta.env.VITE_SENTRY_RELEASE || undefined,
    initialScope: dimensions ? { tags: dimensions, attributes: dimensions } : undefined,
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
      return integrations;
    },
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
    },
    // Neither of these ever comes from our code.
    ignoreErrors: [
      // CefSharp, a browser embedded in email link scanners, rejects a promise of
      // its own with this text.
      /Object Not Found Matching Id:\d+, MethodName:\w+, ParamCount:\d+/,
      // Safari extensions, which run scripts in our pages, lose their own tab.
      /Invalid call to runtime\.sendMessage\(\)\. Tab not found\./,
    ],
    // Crawlers often give up on chunks that are there. Nobody can act on that.
    beforeSend: (event) =>
      botReason && event.exception?.values?.some(({ value }) => isChunkLoadError(value))
        ? null
        : event,
    // Override even an incoming sampled parent for automated traffic.
    ...(botReason
      ? { tracesSampler: () => 0 }
      : { tracesSampleRate: environment === "development" ? 1 : 0.1 }),
    // Trace headers force a CORS preflight, which roughly doubles the time of a
    // public GET. Send them only where the sign-in token forces one anyway. Lists
    // with a numeric ID can be public. WebDriver traffic is the exception: the API
    // recognises it by these headers.
    tracePropagationTargets: !apiOrigin
      ? []
      : botReason === "webdriver"
        ? [apiOrigin + "/"]
        : [new RegExp(`^${apiOrigin}/v1/(users/me|lists(?!/\\d)|admin|chat)(?=[/?]|$)`)],
    // Keep Replay and ReplayCanvas unregistered so errors never buffer recordings.
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: 0,
  });
  setVisitorType("unknown");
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
      countVisitorPageView(route);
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

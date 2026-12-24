import * as Sentry from "@sentry/react";
import { useEffect } from "react";
import {
  createBrowserRouter,
  createRoutesFromChildren,
  matchRoutes,
  useLocation,
  useNavigationType,
} from "react-router-dom";

// Auth callbacks may contain credentials in the URL or a deep link.
const query = new URLSearchParams(location.search);
const isCallback =
  location.pathname.startsWith("/android/") ||
  (query.has("state") && (query.has("code") || query.has("error")));
const dsn = !isCallback && import.meta.env.VITE_SENTRY_DSN;
const environment = import.meta.env.VITE_ENVIRONMENT || import.meta.env.MODE;
const apiBase = import.meta.env.VITE_API_BASE;

if (dsn) {
  Sentry.init({
    dsn,
    environment,
    release: import.meta.env.VITE_SENTRY_RELEASE || undefined,
    integrations: (defaults) => [
      ...defaults.filter(({ name }) => name !== "Console"),
      Sentry.reactRouterBrowserTracingIntegration({
        useEffect,
        useLocation,
        useNavigationType,
        createRoutesFromChildren,
        matchRoutes,
      }),
      Sentry.replayIntegration({
        maskAllText: true,
        maskAllInputs: true,
        blockAllMedia: true,
        networkCaptureBodies: false,
      }),
    ],
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
    },
    tracesSampleRate: environment === "development" ? 1 : 0.1,
    tracePropagationTargets: apiBase
      ? [new URL(apiBase, location.origin).origin + "/"]
      : [],
    replaysSessionSampleRate: 0,
    replaysOnErrorSampleRate: 1,
  });
  if (environment === "development") {
    Sentry.logger.info("Web monitoring initialized");
  }
}

export const createAppRouter = dsn
  ? Sentry.wrapCreateBrowserRouter(createBrowserRouter)
  : createBrowserRouter;

export const rootErrorHandlers = dsn
  ? {
      onCaughtError: Sentry.reactErrorHandler(() => {
        Sentry.logger.warn("React error boundary displayed a fallback");
      }),
      onUncaughtError: Sentry.reactErrorHandler(console.error),
      onRecoverableError: Sentry.reactErrorHandler(console.error),
    }
  : undefined;

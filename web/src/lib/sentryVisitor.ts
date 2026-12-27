import * as Sentry from "@sentry/react";

type VisitorType = "unknown" | "anonymous" | "member";
let visitorType: VisitorType = "unknown";
let pendingRoute: string | undefined;
let timeout: number | undefined;

function flushPageView() {
  if (pendingRoute === undefined) return;
  window.clearTimeout(timeout);
  window.removeEventListener("pagehide", flushPageView);
  Sentry.metrics.count("trigpointing.page_views", 1, { attributes: { route: pendingRoute } });
  pendingRoute = undefined;
}

export function setVisitorType(type: VisitorType) {
  visitorType = type;
  Sentry.setTag("visitor.type", type);
  Sentry.setAttribute("visitor.type", type);
  if (type !== "unknown") flushPageView();
}

// The router records its first view before Auth0 mounts. Give it time to
// resolve, but still count short visits and failed lookups as unknown.
export function countVisitorPageView(route: string) {
  flushPageView();
  pendingRoute = route;
  if (visitorType !== "unknown") {
    flushPageView();
    return;
  }
  timeout = window.setTimeout(flushPageView, 5000);
  window.addEventListener("pagehide", flushPageView);
}

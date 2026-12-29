import { Suspense, type ComponentType } from "react";
import { createAppRouter } from "./instrument";
import { lazyRoute, lazyWithReload } from "./lib/lazyWithReload";
import { RouterProvider, Navigate, Outlet, useParams, useRouteError } from "react-router-dom";
import Layout from "./components/layout/Layout";
import Spinner from "./components/ui/Spinner";
// NotFound is eagerly loaded to ensure it's always available, even if there are deployment issues
import NotFound from "./routes/NotFound";
import NewsPreviewRoute from "./components/news/NewsPreviewRoute";

// High-traffic routes loaded eagerly to eliminate the lazy-chunk round-trip for
// pages that are the most common search-engine entry points.
import Home from "./routes/Home";
import TrigDetail from "./routes/TrigDetail";
import LogDetail from "./routes/LogDetail";

type PageModule = Promise<{ default: ComponentType }>;

/** A page inside the shared Layout, whose code is loaded on demand. */
function page(load: () => PageModule) {
  return { ...lazyRoute(load), HydrateFallback: ContentFallback };
}

/** The same for a page that renders its own layout. */
function fullPage(load: () => PageModule) {
  return { ...lazyRoute(load), HydrateFallback: FullPageFallback };
}

const Logs = page(() => import("./routes/Logs"));
const PhotoAlbum = page(() => import("./routes/PhotoAlbum"));
const PhotoDetail = page(() => import("./routes/PhotoDetail"));
const TrigPhotos = page(() => import("./routes/TrigPhotos"));
const UsersPage = page(() => import("./routes/UsersPage"));
const UserProfile = page(() => import("./routes/UserProfile"));
const UserPhotos = page(() => import("./routes/UserPhotos"));
const Preferences = page(() => import("./routes/Preferences"));
const About = page(() => import("./routes/About"));
const AppDetail = page(() => import("./routes/AppDetail"));
const FindTrigs = page(() => import("./routes/FindTrigs"));
const Map = page(() => import("./routes/Map"));
const Search = fullPage(() => import("./routes/Search"));
const Contact = page(() => import("./routes/Contact"));
const AccountDeletion = page(() => import("./routes/AccountDeletion"));
const News = page(() => import("./routes/News"));
const Attributions = page(() => import("./routes/Attributions"));
const Admin = page(() => import("./routes/Admin"));
const AdminNeedsAttention = page(() => import("./routes/admin/NeedsAttention"));
const AdminLogsNeedsAttention = page(() => import("./routes/admin/LogsNeedsAttention"));
const AdminTrigEdit = page(() => import("./routes/admin/TrigEdit"));
const AdminTrigCreate = page(() => import("./routes/admin/TrigCreate"));
const AdminTypesAdmin = page(() => import("./routes/admin/TypesAdmin"));
const AdminVariantsAdmin = page(() => import("./routes/admin/VariantsAdmin"));
const AdminStatusAdmin = page(() => import("./routes/admin/StatusAdmin"));
const AdminConditionAdmin = page(() => import("./routes/admin/ConditionAdmin"));
const AdminTrigUseAdmin = lazyWithReload(() => import("./routes/admin/TrigUseAdmin"));
const AdminNews = page(() => import("./routes/admin/NewsAdmin"));
const AdminOSNetComparison = page(() => import("./routes/admin/OSNetComparison"));
const AdminIrelandImport = page(() => import("./routes/admin/IrelandImport"));
const SurveyTimeline = page(() => import("./routes/SurveyTimeline"));
const TrigLists = page(() => import("./routes/TrigLists"));
const Experiments = page(() => import("./routes/Experiments"));
const ExperimentIndex = page(() => import("./routes/ExperimentIndex"));
const TrigsV2 = page(() => import("./routes/experiment/TrigsV2"));
const TrigModel = page(() => import("./routes/experiment/TrigModel"));
const Coop = page(() => import("./routes/experiment/Coop"));
const AndroidAuthCallback = fullPage(() => import("./routes/AndroidAuthCallback"));

// Redirect component for old /trig/ URLs
function TrigRedirect() {
  const { trigId } = useParams();
  return <Navigate to={`/trigs/${trigId}`} replace />;
}

function TrigPhotosRedirect() {
  const { trigId } = useParams();
  return <Navigate to={`/trigs/${trigId}/photos`} replace />;
}

function UserLogsRedirect() {
  const { userId } = useParams();
  return <Navigate to={`/logs?user=${userId}`} replace />;
}

/**
 * Shown in the content area while the code for a visitor's first page loads.
 * Renders inside the already-visible Layout (header + footer stay painted),
 * so the only visual change is in the main content area -- avoiding CLS.
 */
function ContentFallback() {
  return (
    <div className="flex items-center justify-center py-24">
      <div className="text-center">
        <Spinner size="lg" />
        <p className="mt-4 text-gray-600 dark:text-gray-400">Loading...</p>
      </div>
    </div>
  );
}

/**
 * Full-viewport fallback for routes that render their own layout
 * (Search, AndroidAuthCallback) and don't sit inside the shared Layout.
 */
function FullPageFallback() {
  return (
    <div className="flex items-center justify-center min-h-dvh bg-gray-50 dark:bg-gray-900">
      <div className="text-center">
        <Spinner size="lg" />
        <p className="mt-4 text-gray-600 dark:text-gray-400">Loading...</p>
      </div>
    </div>
  );
}

/**
 * Root layout route: renders the shared Header + Footer eagerly, and wraps the
 * child route's <Outlet /> in Suspense so the page chrome is always visible
 * while a page recovers from code that couldn't be loaded (see lazyRoute).
 */
function LayoutRoute() {
  return (
    <Layout>
      <Suspense fallback={<ContentFallback />}>
        <Outlet />
      </Suspense>
    </Layout>
  );
}

/** The same boundary for routes outside the Layout. */
function RootRoute() {
  return (
    <Suspense fallback={<FullPageFallback />}>
      <Outlet />
    </Suspense>
  );
}

/**
 * Pass errors on to the app's own error boundaries (see main.tsx). Without this,
 * React Router shows its built-in "Unexpected Application Error!" page.
 */
function RouteError(): never {
  throw useRouteError();
}

const router = createAppRouter(
  [{ element: <RootRoute />, errorElement: <RouteError />, children: [
    // Routes that use the shared Layout (Header + content + Footer)
    {
      element: <LayoutRoute />,
      children: [
        { path: "/", element: <Home /> },
        { path: "/logs", ...Logs },
        { path: "/users", ...UsersPage },
        { path: "/trigs", ...FindTrigs },
        { path: "/map", ...Map },
        { path: "/logs/:logId", element: <LogDetail /> },
        { path: "/photos", ...PhotoAlbum },
        { path: "/photos/:photo_id", ...PhotoDetail },
        // Redirect old /trig/ URLs to /trigs/ for backwards compatibility
        { path: "/trig/:trigId", element: <TrigRedirect /> },
        { path: "/trig/:trigId/photos", element: <TrigPhotosRedirect /> },
        // New canonical /trigs/ routes
        { path: "/trigs/:trigId", element: <TrigDetail /> },
        { path: "/trigs/:trigId/photos", ...TrigPhotos },
        { path: "/profile/:userId", ...UserProfile },
        { path: "/profile/:userId/logs", element: <UserLogsRedirect /> },
        { path: "/profile/:userId/photos", ...UserPhotos },
        { path: "/profile", ...UserProfile },
        { path: "/preferences", ...Preferences },
        { path: "/account/delete", ...AccountDeletion },
        { path: "/lists", ...TrigLists },
        { path: "/lists/:listId", ...TrigLists },
        { path: "/settings", element: <Navigate to="/preferences" replace /> },
        { path: "/about", ...About },
        { path: "/app/:id", ...AppDetail },
        // Self-service legacy migration has closed; old links go to the contact form.
        { path: "/legacy-migration", element: <Navigate to="/contact" replace /> },
        { path: "/contact", ...Contact },
        { path: "/attributions", ...Attributions },
        // Experimental routes
        { path: "/experiment", ...ExperimentIndex },
        { path: "/experiment/survey-timeline", ...SurveyTimeline },
        { path: "/experiment/coordinates", ...Experiments },
        { path: "/experiment/trigs-v2", ...TrigsV2 },
        { path: "/experiment/3d-model", ...TrigModel },
        { path: "/experiment/coop", ...Coop },
        // Admin routes
        { path: "/admin", ...Admin },
        { path: "/admin/needs-attention", ...AdminNeedsAttention },
        { path: "/admin/attention/logs", ...AdminLogsNeedsAttention },
        { path: "/admin/trigs/new", ...AdminTrigCreate },
        { path: "/admin/trigs/:trigId/edit", ...AdminTrigEdit },
        { path: "/admin/types", ...AdminTypesAdmin },
        { path: "/admin/variants", ...AdminVariantsAdmin },
        { path: "/admin/status", ...AdminStatusAdmin },
        { path: "/admin/condition", ...AdminConditionAdmin },
        { path: "/admin/historic-use", element: <AdminTrigUseAdmin kind="historic" /> },
        { path: "/admin/recent-use", element: <AdminTrigUseAdmin kind="current" /> },
        { path: "/admin/osnet", ...AdminOSNetComparison },
        { path: "/admin/ireland-import", ...AdminIrelandImport },
        // On trial: Not Found for everyone else
        {
          element: <NewsPreviewRoute />,
          children: [
            { path: "/news", ...News },
            { path: "/admin/news", ...AdminNews },
          ],
        },
        { path: "*", element: <NotFound /> },
      ],
    },
    // Routes that render their own layout (no shared Header/Footer)
    { path: "/search", ...Search },
    { path: "/android/uk.trigpointing.android/callback", ...AndroidAuthCallback },
    { path: "/android/uk.trigpointing.android.debug/callback", ...AndroidAuthCallback },
  ] }],
  {
    basename: import.meta.env.BASE_URL,
  }
);

export default function AppRouter() {
  return <RouterProvider router={router} />;
}

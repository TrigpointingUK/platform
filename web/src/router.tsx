import { Suspense } from "react";
import { createAppRouter } from "./instrument";
import { lazyWithReload } from "./lib/lazyWithReload";
import { RouterProvider, Navigate, Outlet, useParams, useRouteError } from "react-router-dom";
import Layout from "./components/layout/Layout";
import Spinner from "./components/ui/Spinner";
// NotFound is eagerly loaded to ensure it's always available, even if there are deployment issues
import NotFound from "./routes/NotFound";

// High-traffic routes loaded eagerly to eliminate the lazy-chunk round-trip for
// pages that are the most common search-engine entry points.
import Home from "./routes/Home";
import TrigDetail from "./routes/TrigDetail";
import LogDetail from "./routes/LogDetail";

const Logs = lazyWithReload(() => import("./routes/Logs"));
const PhotoAlbum = lazyWithReload(() => import("./routes/PhotoAlbum"));
const PhotoDetail = lazyWithReload(() => import("./routes/PhotoDetail"));
const TrigPhotos = lazyWithReload(() => import("./routes/TrigPhotos"));
const UsersPage = lazyWithReload(() => import("./routes/UsersPage"));
const UserProfile = lazyWithReload(() => import("./routes/UserProfile"));
const UserPhotos = lazyWithReload(() => import("./routes/UserPhotos"));
const Preferences = lazyWithReload(() => import("./routes/Preferences"));
const About = lazyWithReload(() => import("./routes/About"));
const AppDetail = lazyWithReload(() => import("./routes/AppDetail"));
const FindTrigs = lazyWithReload(() => import("./routes/FindTrigs"));
const Map = lazyWithReload(() => import("./routes/Map"));
const Search = lazyWithReload(() => import("./routes/Search"));
const Contact = lazyWithReload(() => import("./routes/Contact"));
const AccountDeletion = lazyWithReload(() => import("./routes/AccountDeletion"));
const Attributions = lazyWithReload(() => import("./routes/Attributions"));
const Admin = lazyWithReload(() => import("./routes/Admin"));
const AdminNeedsAttention = lazyWithReload(() => import("./routes/admin/NeedsAttention"));
const AdminLogsNeedsAttention = lazyWithReload(() => import("./routes/admin/LogsNeedsAttention"));
const AdminTrigEdit = lazyWithReload(() => import("./routes/admin/TrigEdit"));
const AdminTrigCreate = lazyWithReload(() => import("./routes/admin/TrigCreate"));
const AdminTypesAdmin = lazyWithReload(() => import("./routes/admin/TypesAdmin"));
const AdminVariantsAdmin = lazyWithReload(() => import("./routes/admin/VariantsAdmin"));
const AdminStatusAdmin = lazyWithReload(() => import("./routes/admin/StatusAdmin"));
const AdminConditionAdmin = lazyWithReload(() => import("./routes/admin/ConditionAdmin"));
const AdminTrigUseAdmin = lazyWithReload(() => import("./routes/admin/TrigUseAdmin"));
const AdminOSNetComparison = lazyWithReload(() => import("./routes/admin/OSNetComparison"));
const AdminIrelandImport = lazyWithReload(() => import("./routes/admin/IrelandImport"));
const SurveyTimeline = lazyWithReload(() => import("./routes/SurveyTimeline"));
const TrigLists = lazyWithReload(() => import("./routes/TrigLists"));
const Experiments = lazyWithReload(() => import("./routes/Experiments"));
const ExperimentIndex = lazyWithReload(() => import("./routes/ExperimentIndex"));
const TrigsV2 = lazyWithReload(() => import("./routes/experiment/TrigsV2"));
const TrigModel = lazyWithReload(() => import("./routes/experiment/TrigModel"));
const Coop = lazyWithReload(() => import("./routes/experiment/Coop"));
const AndroidAuthCallback = lazyWithReload(() => import("./routes/AndroidAuthCallback"));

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
 * Fallback shown in the content area while a lazy route chunk loads.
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
 * child route's <Outlet /> in Suspense so the page chrome is always visible.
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

/**
 * Pass errors on to the app's own error boundaries (see main.tsx). Without this,
 * React Router shows its built-in "Unexpected Application Error!" page.
 */
function RouteError(): never {
  throw useRouteError();
}

const router = createAppRouter(
  [{ errorElement: <RouteError />, children: [
    // Routes that use the shared Layout (Header + content + Footer)
    {
      element: <LayoutRoute />,
      children: [
        { path: "/", element: <Home /> },
        { path: "/logs", element: <Logs /> },
        { path: "/users", element: <UsersPage /> },
        { path: "/trigs", element: <FindTrigs /> },
        { path: "/map", element: <Map /> },
        { path: "/logs/:logId", element: <LogDetail /> },
        { path: "/photos", element: <PhotoAlbum /> },
        { path: "/photos/:photo_id", element: <PhotoDetail /> },
        // Redirect old /trig/ URLs to /trigs/ for backwards compatibility
        { path: "/trig/:trigId", element: <TrigRedirect /> },
        { path: "/trig/:trigId/photos", element: <TrigPhotosRedirect /> },
        // New canonical /trigs/ routes
        { path: "/trigs/:trigId", element: <TrigDetail /> },
        { path: "/trigs/:trigId/photos", element: <TrigPhotos /> },
        { path: "/profile/:userId", element: <UserProfile /> },
        { path: "/profile/:userId/logs", element: <UserLogsRedirect /> },
        { path: "/profile/:userId/photos", element: <UserPhotos /> },
        { path: "/profile", element: <UserProfile /> },
        { path: "/preferences", element: <Preferences /> },
        { path: "/account/delete", element: <AccountDeletion /> },
        { path: "/lists", element: <TrigLists /> },
        { path: "/lists/:listId", element: <TrigLists /> },
        { path: "/settings", element: <Navigate to="/preferences" replace /> },
        { path: "/about", element: <About /> },
        { path: "/app/:id", element: <AppDetail /> },
        // Self-service legacy migration has closed; old links go to the contact form.
        { path: "/legacy-migration", element: <Navigate to="/contact" replace /> },
        { path: "/contact", element: <Contact /> },
        { path: "/attributions", element: <Attributions /> },
        // Experimental routes
        { path: "/experiment", element: <ExperimentIndex /> },
        { path: "/experiment/survey-timeline", element: <SurveyTimeline /> },
        { path: "/experiment/coordinates", element: <Experiments /> },
        { path: "/experiment/trigs-v2", element: <TrigsV2 /> },
        { path: "/experiment/3d-model", element: <TrigModel /> },
        { path: "/experiment/coop", element: <Coop /> },
        // Admin routes
        { path: "/admin", element: <Admin /> },
        { path: "/admin/needs-attention", element: <AdminNeedsAttention /> },
        { path: "/admin/attention/logs", element: <AdminLogsNeedsAttention /> },
        { path: "/admin/trigs/new", element: <AdminTrigCreate /> },
        { path: "/admin/trigs/:trigId/edit", element: <AdminTrigEdit /> },
        { path: "/admin/types", element: <AdminTypesAdmin /> },
        { path: "/admin/variants", element: <AdminVariantsAdmin /> },
        { path: "/admin/status", element: <AdminStatusAdmin /> },
        { path: "/admin/condition", element: <AdminConditionAdmin /> },
        { path: "/admin/historic-use", element: <AdminTrigUseAdmin kind="historic" /> },
        { path: "/admin/recent-use", element: <AdminTrigUseAdmin kind="current" /> },
        { path: "/admin/osnet", element: <AdminOSNetComparison /> },
        { path: "/admin/ireland-import", element: <AdminIrelandImport /> },
        { path: "*", element: <NotFound /> },
      ],
    },
    // Routes that render their own layout (no shared Header/Footer)
    {
      path: "/search",
      element: (
        <Suspense fallback={<FullPageFallback />}>
          <Search />
        </Suspense>
      ),
    },
    {
      path: "/android/uk.trigpointing.android/callback",
      element: (
        <Suspense fallback={<FullPageFallback />}>
          <AndroidAuthCallback />
        </Suspense>
      ),
    },
    {
      path: "/android/uk.trigpointing.android.debug/callback",
      element: (
        <Suspense fallback={<FullPageFallback />}>
          <AndroidAuthCallback />
        </Suspense>
      ),
    },
  ] }],
  {
    basename: import.meta.env.BASE_URL,
  }
);

export default function AppRouter() {
  return <RouterProvider router={router} />;
}

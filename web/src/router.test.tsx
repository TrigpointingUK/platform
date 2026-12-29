import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Link } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ErrorBoundary from "./components/ErrorBoundary";

type Page = { default: () => string };
const { about, attributions } = vi.hoisted(() => {
  const pending = () => {
    let finish!: (page: Page) => void;
    const loaded = new Promise<Page>((resolve) => { finish = resolve; });
    return { loaded, finish };
  };
  return { about: pending(), attributions: pending() };
});

vi.mock("./components/layout/Layout", () => ({
  default: ({ children }: { children: React.ReactNode }) => <><header>Site</header>{children}</>,
}));
vi.mock("./routes/Home", () => ({ default: () => <Link to="/attributions">Credits</Link> }));
vi.mock("./routes/About", () => about.loaded);
vi.mock("./routes/Attributions", () => attributions.loaded);
vi.mock("./routes/Contact", () => ({
  default: () => {
    throw new Error("broken page");
  },
}));

beforeEach(() => {
  vi.resetModules();
});

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("shows the app's error page, not React Router's, when a page breaks", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  history.replaceState(null, "", "/contact");
  const { default: AppRouter } = await import("./router");
  await act(async () => {
    render(<ErrorBoundary><AppRouter /></ErrorBoundary>);
  });
  expect(await screen.findByText("Something went wrong")).toBeInTheDocument();
  expect(screen.queryByText(/Unexpected Application Error/)).not.toBeInTheDocument();
});

it("shows the site's header and a loading message, then the first page", async () => {
  history.replaceState(null, "", "/about");
  const { default: AppRouter } = await import("./router");
  await act(async () => { render(<AppRouter />); });
  expect(screen.getByText("Site")).toBeInTheDocument();
  expect(screen.getByText("Loading...")).toBeInTheDocument();

  // Outside act(), which turns off the 300 ms React.lazy would add here
  const start = performance.now();
  about.finish({ default: () => "About page" });
  expect(await screen.findByText("About page")).toBeInTheDocument();
  expect(performance.now() - start).toBeLessThan(200);
});

it("keeps the current page up until the next one is ready", async () => {
  const { default: AppRouter } = await import("./router");
  await act(async () => { render(<AppRouter />); });
  await act(async () => { fireEvent.click(screen.getByText("Credits")); });
  expect(screen.getByText("Credits")).toBeInTheDocument();
  await act(async () => attributions.finish({ default: () => "Attributions page" }));
  expect(await screen.findByText("Attributions page")).toBeInTheDocument();
  expect(location.pathname).toBe("/attributions");
});

import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import ErrorBoundary from "./components/ErrorBoundary";

vi.mock("./components/layout/Layout", () => ({
  default: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("./routes/Contact", () => ({
  default: () => {
    throw new Error("broken page");
  },
}));

afterEach(() => {
  history.replaceState(null, "", "/");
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

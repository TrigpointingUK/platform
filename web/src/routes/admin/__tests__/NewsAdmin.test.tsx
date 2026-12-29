import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import toast from "react-hot-toast";
import { beforeEach, expect, it, vi } from "vitest";
import {
  createSiteNews,
  deleteSiteNews,
  fetchSiteNewsAdmin,
  updateSiteNews,
  type SiteNewsAdminItem,
} from "../../../lib/api";
import { addDays, ukToday } from "../../../lib/newsFormat";
import NewsAdmin from "../NewsAdmin";

const { admin } = vi.hoisted(() => ({ admin: { hasAdminRole: true, hasAdminScope: true } }));
vi.mock("@auth0/auth0-react", () => ({ useAuth0: () => ({ getAccessTokenSilently: vi.fn() }) }));
vi.mock("../../../hooks/useAdminAuth", () => ({ useAdminAuth: () => admin }));
vi.mock("react-hot-toast", () => ({ default: { success: vi.fn(), error: vi.fn() } }));
vi.mock("../../../lib/api", () => ({
  createSiteNews: vi.fn(),
  deleteSiteNews: vi.fn(),
  fetchSiteNewsAdmin: vi.fn(),
  updateSiteNews: vi.fn(),
  requireAccessToken: vi.fn(async () => "token"),
}));

const today = ukToday();
const live: SiteNewsAdminItem = {
  id: 1,
  title: "Live item",
  summary: "Words",
  link: "/map",
  is_important: false,
  is_draft: false,
  publish_on: today,
  expires_on: null,
  status: "live",
  created_at: "",
  updated_at: "",
};
const draft: SiteNewsAdminItem = { ...live, id: 2, title: "Draft item", is_draft: true, status: "draft" };

let client: QueryClient;
function renderPage() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </MemoryRouter>
  );
  return render(<NewsAdmin />, { wrapper });
}

const type = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  vi.clearAllMocks();
  window.scrollTo = vi.fn();
  Object.assign(admin, { hasAdminRole: true, hasAdminScope: true });
  vi.mocked(fetchSiteNewsAdmin).mockResolvedValue([live, draft]);
});

it("lists news with its status", async () => {
  renderPage();
  expect(await screen.findByText("Live item")).toBeInTheDocument();
  expect(screen.getByText("Live")).toBeInTheDocument();
  expect(screen.getByText("Draft")).toBeInTheDocument();
});

it("publishes from today for 30 days by default, and refreshes news everywhere", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "Add news" }));
  const invalidate = vi.spyOn(client, "invalidateQueries");
  type(/^title/i, " Hello ");
  type(/^summary/i, "World");
  type(/^link/i, "/trigs/1");
  fireEvent.click(screen.getByRole("checkbox"));

  const preview = within(screen.getByTestId("news-preview"));
  expect(preview.getByText("World")).toBeInTheDocument();
  expect(preview.getByRole("link")).toHaveAttribute("href", "/trigs/1");

  press("Publish");
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("News published"));
  expect(createSiteNews).toHaveBeenCalledWith(
    {
      title: "Hello",
      summary: "World",
      link: "/trigs/1",
      is_important: true,
      is_draft: false,
      publish_on: today,
      expires_on: addDays(today, 30),
    },
    "token"
  );
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ["site-news"] });
  expect(screen.queryByLabelText(/^title/i)).toBeNull();
});

it("moves the default expiry with the publish date, until it's changed", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "Add news" }));
  const later = addDays(today, 10);
  type(/^publish on/i, later);
  expect(screen.getByLabelText(/^last day/i)).toHaveValue(addDays(today, 40));
  expect(screen.getByRole("button", { name: "Schedule" })).toBeInTheDocument();

  type(/^last day/i, "");
  type(/^publish on/i, today);
  expect(screen.getByLabelText(/^last day/i)).toHaveValue("");
  type(/^title/i, "x");
  type(/^summary/i, "y");
  press("Save draft");
  await waitFor(() => expect(createSiteNews).toHaveBeenCalled());
  expect(vi.mocked(createSiteNews).mock.calls[0][0]).toMatchObject({
    is_draft: true,
    link: null,
    expires_on: null,
  });
});

it("won't save a bad link, an empty title, or an expiry before publishing", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "Add news" }));
  type(/^title/i, "   ");
  type(/^summary/i, "y");
  press("Save draft");
  type(/^title/i, "x");
  type(/^link/i, "javascript:alert(1)");
  press("Save draft");
  expect(toast.error).toHaveBeenCalledTimes(2);
  type(/^link/i, "");
  type(/^last day/i, addDays(today, -1));
  press("Save draft");
  expect(createSiteNews).not.toHaveBeenCalled();
});

it("publishes a draft, and turns a published item back into one", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: 'Edit "Draft item"' }));
  press("Publish");
  await waitFor(() =>
    expect(updateSiteNews).toHaveBeenCalledWith(2, expect.objectContaining({ is_draft: false }), "token")
  );
  await waitFor(() => expect(screen.queryByLabelText(/^title/i)).toBeNull());

  press('Edit "Live item"');
  press("Change to draft");
  await waitFor(() =>
    expect(updateSiteNews).toHaveBeenCalledWith(1, expect.objectContaining({ is_draft: true }), "token")
  );
});

it("keeps the form open if saving fails", async () => {
  vi.mocked(updateSiteNews).mockRejectedValueOnce(new Error("HTTP 500"));
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: 'Edit "Live item"' }));
  type(/^title/i, "Changed");
  press("Save changes");
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("HTTP 500"));
  expect(screen.getByLabelText(/^title/i)).toHaveValue("Changed");
});

it("deletes only after confirming", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: 'Delete "Live item"' }));
  expect(deleteSiteNews).not.toHaveBeenCalled();
  press("Delete");
  await waitFor(() => expect(deleteSiteNews).toHaveBeenCalledWith(1, "token"));
});

it("is refused to anyone who isn't an admin", () => {
  admin.hasAdminRole = false;
  renderPage();
  expect(screen.getByText("Access Denied")).toBeInTheDocument();
  expect(fetchSiteNewsAdmin).not.toHaveBeenCalled();
});

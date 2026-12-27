import { render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SentryUser from "../SentryUser";

const { session, get, setUser, setTag, setAttribute } = vi.hoisted(() => ({
  session: { isAuthenticated: true, isLoading: false, user: { sub: "auth0|alice" } },
  get: vi.fn(),
  setUser: vi.fn(),
  setTag: vi.fn(),
  setAttribute: vi.fn(),
}));

vi.mock("@auth0/auth0-react", () => ({ useAuth0: () => session }));
vi.mock("../../lib/api", () => ({ authenticatedGet: get }));
vi.mock("@sentry/react", () => ({
  setUser,
  setTag,
  setAttribute,
}));

function expectVisitor(type: string) {
  expect(setTag).toHaveBeenLastCalledWith("visitor.type", type);
  expect(setAttribute).toHaveBeenLastCalledWith("visitor.type", type);
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const tree = () => <QueryClientProvider client={client}><SentryUser /></QueryClientProvider>;
  const view = render(tree());
  return { client, refresh: () => view.rerender(tree()), unmount: view.unmount };
}

describe("Sentry member identity", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    session.isAuthenticated = true;
    session.isLoading = false;
    session.user.sub = "auth0|alice";
    get.mockResolvedValue({
      id: 42, name: "Hiker", email: "private@example.invalid", auth0_user_id: session.user.sub,
    });
  });

  it("sets only the member ID and username, clearing identity on logout", async () => {
    const { refresh } = setup();
    expectVisitor("unknown");
    await waitFor(() => expect(setUser).toHaveBeenLastCalledWith({ id: "42", username: "Hiker" }));
    expectVisitor("member");
    session.isAuthenticated = false;
    refresh();
    expect(setUser).toHaveBeenLastCalledWith(null);
    expectVisitor("anonymous");
  });

  it("does not reuse a cached profile when switching accounts", async () => {
    const { refresh, unmount } = setup();
    await waitFor(() => expect(setUser).toHaveBeenLastCalledWith({ id: "42", username: "Hiker" }));
    session.user.sub = "auth0|bob";
    get.mockResolvedValue({ id: 43, name: "Walker", auth0_user_id: session.user.sub });
    refresh();
    expect(setUser).toHaveBeenLastCalledWith(null);
    expectVisitor("unknown");
    await waitFor(() => expect(setUser).toHaveBeenLastCalledWith({ id: "43", username: "Walker" }));
    expectVisitor("member");
    unmount();
    expect(setUser).toHaveBeenLastCalledWith(null);
    expectVisitor("unknown");
  });

  it("ignores a mismatched profile", async () => {
    session.user.sub = "auth0|other";
    const { client, refresh } = setup();
    await waitFor(() => expect(client.isFetching()).toBe(0));
    refresh();
    expect(setUser.mock.calls.every(([user]) => user === null)).toBe(true);
    expectVisitor("unknown");
  });

  it.each(["member@example.invalid", "auth0|alice"])("omits a sensitive username %s", async name => {
    get.mockResolvedValue({ id: 42, name, auth0_user_id: session.user.sub });
    setup();
    await waitFor(() => expect(setUser).toHaveBeenLastCalledWith({ id: "42" }));
  });

  it("does not request a profile for a visitor", () => {
    session.isAuthenticated = false;
    session.isLoading = true;
    const { refresh } = setup();
    expectVisitor("unknown");
    session.isLoading = false;
    refresh();
    expectVisitor("anonymous");
    expect(get).not.toHaveBeenCalled();
    expect(setUser).toHaveBeenCalledWith(null);
  });
});

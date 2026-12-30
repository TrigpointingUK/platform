import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const original = Object.getOwnPropertyDescriptor(window, "localStorage")!;

function replaceLocalStorage(get: () => Storage | null) {
  Object.defineProperty(window, "localStorage", { get, configurable: true });
}

describe("localStorageFallback", () => {
  beforeEach(() => {
    vi.resetModules();
  });

  afterEach(() => {
    Object.defineProperty(window, "localStorage", original);
  });

  it("leaves a working localStorage alone", async () => {
    const before = window.localStorage;
    await import("../localStorageFallback");
    expect(window.localStorage).toBe(before);
  });

  it.each([
    ["is null", () => null],
    [
      "throws when read",
      () => {
        throw new DOMException("Access is denied", "SecurityError");
      },
    ],
  ])("keeps items in memory where localStorage %s", async (_, get) => {
    replaceLocalStorage(get);
    await import("../localStorageFallback");

    expect(localStorage.getItem("theme")).toBeNull();
    expect(localStorage.getItem("getItem")).toBeNull();
    localStorage.setItem("theme", "dark");
    localStorage.setItem("other", "1");
    expect(localStorage.getItem("theme")).toBe("dark");
    expect(localStorage.length).toBe(2);
    expect(localStorage.key(1)).toBe("other");
    expect(localStorage.key(2)).toBeNull();
    // How the Auth0 SDK finds its tokens
    expect(Object.keys(localStorage)).toEqual(["theme", "other"]);

    localStorage.removeItem("theme");
    expect(localStorage.getItem("theme")).toBeNull();
    localStorage.clear();
    expect(localStorage.length).toBe(0);
  });
});

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { addDays, formatNewsDate, newsLinkKind, ukToday } from "../newsFormat";
import {
  DISMISSALS_KEY,
  NEWS_KEY,
  SIGNED_OUT,
  claimSignedOutDismissals,
  dismiss,
  dismissalsFor,
  getDismissalsSnapshot,
  loadNews,
  markSynced,
  saveNews,
  subscribeToDismissals,
} from "../newsStorage";

const get = (account: string) => dismissalsFor(getDismissalsSnapshot(), account);

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("news dates", () => {
  it("changes day at midnight in the UK, summer and winter", () => {
    expect(ukToday(new Date("2026-07-01T23:30:00Z"))).toBe("2026-07-02");
    expect(ukToday(new Date("2026-12-01T23:30:00Z"))).toBe("2026-12-01");
  });

  it("adds days across months and clock changes", () => {
    expect(addDays("2026-12-29", 30)).toBe("2027-01-28");
    expect(addDays("2026-03-28", 2)).toBe("2026-03-30");
  });

  it("shows the date it was given", () => {
    expect(formatNewsDate("2027-01-03")).toBe("3 Jan 2027");
  });
});

describe("news links", () => {
  it.each(["/", "/trigs/1", "/map?x=1"])("treats %s as a page on this site", (link) => {
    expect(newsLinkKind(link)).toBe("site");
  });

  it.each(["https://forum.trigpointing.uk/viewtopic.php?t=465", "http://example.com"])(
    "treats %s as a web address",
    (link) => expect(newsLinkKind(link)).toBe("web")
  );

  it.each(["", "javascript:alert(1)", "//evil.example", "/\\evil.example", "https://", "/\t/x", "forum"])(
    "refuses %j",
    (link) => expect(newsLinkKind(link)).toBeNull()
  );
});

describe("news storage", () => {
  it("returns saved news with its age, and nothing if it's damaged", () => {
    expect(loadNews()).toBeUndefined();
    saveNews([]);
    expect(loadNews()).toEqual({ items: [], fetchedAt: expect.any(Number) });
    localStorage.setItem(NEWS_KEY, "{oops");
    expect(loadNews()).toBeUndefined();
  });

  it("keeps each account's dismissals apart", () => {
    dismiss("a", [1, 2]);
    dismiss("b", [3]);
    expect(get("a")).toEqual({ dismissed: [1, 2], pending: [1, 2] });
    expect(get("b")).toEqual({ dismissed: [3], pending: [3] });
    expect(get("c")).toEqual({ dismissed: [], pending: [] });
  });

  it("clears pending dismissals once the API has them", () => {
    dismiss("a", [1, 2]);
    markSynced("a", [2, 9]);
    expect(get("a")).toEqual({ dismissed: [1, 2, 9], pending: [1] });
  });

  it("moves signed-out dismissals to the member who signs in", () => {
    markSynced("a", [1]);
    dismiss(SIGNED_OUT, [1, 2]);
    expect(get(SIGNED_OUT).pending).toEqual([]);

    claimSignedOutDismissals("a");
    expect(get("a")).toEqual({ dismissed: [1, 2], pending: [2] });
    expect(get(SIGNED_OUT).dismissed).toEqual([]);
  });

  it("survives damaged storage", () => {
    localStorage.setItem(DISMISSALS_KEY, '{"a": 5}');
    expect(get("a").dismissed).toEqual([]);
    dismiss("a", [1]);
    expect(get("a").dismissed).toEqual([1]);
  });

  it("still hides items when the browser won't store anything", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeToDismissals(listener);
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    dismiss("a", [1]);
    expect(get("a").dismissed).toEqual([1]);
    expect(listener).toHaveBeenCalledTimes(1);

    setItem.mockRestore();
    dismiss("a", [2]);
    expect(get("a").dismissed).toEqual([1, 2]);
    expect(localStorage.getItem(DISMISSALS_KEY)).toContain("[1,2]");
    unsubscribe();
  });
});

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchPhotoRating } from "../photoRatings";

const fetchMock = vi.fn();
const rating = (id: number) => ({ average_score: id, vote_count: 1, user_score: null });

const requestedIds = () =>
  fetchMock.mock.calls.map(([, init]) => JSON.parse(init.body).photo_ids as number[]);

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", fetchMock);
  fetchMock.mockReset().mockImplementation(async (_url, init) => ({
    ok: true,
    json: async () => ({
      ratings: Object.fromEntries(
        JSON.parse(init.body).photo_ids.map((id: number) => [id, rating(id)]),
      ),
    }),
  }));
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("fetchPhotoRating", () => {
  it("sends one request for photos asked for together", async () => {
    const results = Promise.all([1, 2, 2, 3].map(fetchPhotoRating));
    await vi.runAllTimersAsync();

    expect(await results).toEqual([rating(1), rating(2), rating(2), rating(3)]);
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/v1\/photos\/ratings$/);
    expect(requestedIds()).toEqual([[1, 2, 3]]);
  });

  it("keeps each request within the API's limit of 200 photos", async () => {
    const results = Promise.all(Array.from({ length: 450 }, (_, i) => fetchPhotoRating(i + 1)));
    await vi.runAllTimersAsync();

    expect(await results).toHaveLength(450);
    expect(requestedIds().map((ids) => ids.length)).toEqual([200, 200, 50]);
  });

  it("starts a new request for photos asked for later", async () => {
    const first = fetchPhotoRating(1);
    await vi.runAllTimersAsync();
    const second = fetchPhotoRating(2);
    await vi.runAllTimersAsync();

    await Promise.all([first, second]);
    expect(requestedIds()).toEqual([[1], [2]]);
  });

  it("rejects every photo in a failed request, and one with no rating", async () => {
    fetchMock.mockResolvedValueOnce({ ok: false });
    const failed = Promise.allSettled([fetchPhotoRating(1), fetchPhotoRating(2)]);
    await vi.runAllTimersAsync();
    expect((await failed).map((r) => r.status)).toEqual(["rejected", "rejected"]);

    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ ratings: { 1: rating(1) } }),
    });
    const partial = Promise.allSettled([fetchPhotoRating(1), fetchPhotoRating(2)]);
    await vi.runAllTimersAsync();
    expect((await partial).map((r) => r.status)).toEqual(["fulfilled", "rejected"]);
  });
});

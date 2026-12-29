import { describe, expect, it } from "vitest";
import { QueryClient, type QueryKey } from "@tanstack/react-query";
import type { Photo } from "../api";
import {
  invalidateLogQueries,
  invalidatePhotoQueries,
  updateRotatedPhoto,
} from "../queryInvalidation";

// Keys as the hooks build them (useTrigDetail, useTrigLogs, useTrigPhotos,
// useUserTrigLogs, useLogDetail, useLogPhotos, PhotoDetail, UserPhotos...).
const PHOTO_BEARING: QueryKey[] = [
  ["trig", 10077, "details"],
  ["trig", 10077, "logs"],
  ["trig", 10077, "photos"],
  ["logs", "trig", 10077, "user", 1],
  ["logs", "recent", 10],
  ["log", 150638],
  ["logPhotos", 150638],
  ["photo", 143487],
  ["user", 1, "photos"],
];

const LOG_ONLY: QueryKey[] = [
  ["user", "logged-trigs"],
  ["user-log-status", "1,2,3"],
  ["trigs", "points", {}],
  ["siteStats"],
];

const UNRELATED: QueryKey[] = [["trig-lists", "mine"], ["reference", "conditions"]];

function seed(keys: QueryKey[]): QueryClient {
  const client = new QueryClient();
  for (const key of keys) client.setQueryData(key, {});
  return client;
}

function invalidated(client: QueryClient, key: QueryKey): boolean {
  return client.getQueryState(key)?.isInvalidated ?? false;
}

describe("invalidatePhotoQueries", () => {
  it("marks every query that can show a photo as stale", () => {
    const client = seed([...PHOTO_BEARING, ...UNRELATED]);
    invalidatePhotoQueries(client);
    for (const key of PHOTO_BEARING) expect(invalidated(client, key), JSON.stringify(key)).toBe(true);
    for (const key of UNRELATED) expect(invalidated(client, key), JSON.stringify(key)).toBe(false);
  });
});

describe("invalidateLogQueries", () => {
  it("also refreshes counts, logged status and site stats", () => {
    const client = seed([...PHOTO_BEARING, ...LOG_ONLY, ...UNRELATED]);
    invalidateLogQueries(client);
    for (const key of [...PHOTO_BEARING, ...LOG_ONLY]) {
      expect(invalidated(client, key), JSON.stringify(key)).toBe(true);
    }
    for (const key of UNRELATED) expect(invalidated(client, key), JSON.stringify(key)).toBe(false);
  });
});

describe("the photo album", () => {
  const ALBUM: QueryKey = ["photos", "infinite", "unseen"];

  it.each([invalidatePhotoQueries, invalidateLogQueries])(
    "starts afresh after other changes (%o)",
    (invalidate) => {
      const client = seed([ALBUM]);
      invalidate(client);
      expect(client.getQueryData(ALBUM)).toBeUndefined();
    }
  );
});

describe("updateRotatedPhoto", () => {
  const PAGED: QueryKey[] = [
    ["photos", "infinite", "unseen"],
    ["photos", "infinite", "all"],
    ["trig", 10077, "photos"],
    ["user", "1", "photos"],
  ];
  const photo = (id: number, url: string) =>
    ({ id, photo_url: url, icon_url: `i-${url}`, width: 4, height: 3, trig_name: "Leith Hill" }) as Photo;
  const rotated = { ...photo(2, "new.jpg"), width: 3, height: 4, trig_name: undefined } as Photo;

  it("updates the photo in paged lists without marking them for a refetch", async () => {
    const others = PHOTO_BEARING.filter((key) => key[2] !== "photos");
    const client = seed(others);
    const pages = [{ items: [photo(3, "c.jpg")] }, { items: [photo(2, "b.jpg"), photo(1, "a.jpg")] }];
    for (const key of PAGED) client.setQueryData(key, { pages, pageParams: [0, 24] });

    await updateRotatedPhoto(client, rotated);

    for (const key of PAGED) {
      expect(invalidated(client, key), JSON.stringify(key)).toBe(false);
      const data = client.getQueryData<{ pages: { items: Photo[] }[] }>(key)!;
      expect(data.pages[0]).toBe(pages[0]);
      expect(data.pages[1].items).toEqual([
        { ...photo(2, "new.jpg"), width: 3, height: 4 },
        photo(1, "a.jpg"),
      ]);
    }
    for (const key of others) expect(invalidated(client, key), JSON.stringify(key)).toBe(true);
  });
});

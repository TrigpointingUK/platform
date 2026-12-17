import { describe, expect, it } from "vitest";
import { QueryClient, type QueryKey } from "@tanstack/react-query";
import { invalidateLogQueries, invalidatePhotoQueries } from "../queryInvalidation";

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
  ["photos", "infinite", "all"],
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

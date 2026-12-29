const API_BASE = import.meta.env.VITE_API_BASE as string;

export interface PhotoRating {
  average_score: number | null;
  vote_count: number;
  user_score: number | null;
}

/** How long to collect photo IDs before asking the API for them together. */
const COLLECT_MS = 20;
/** The most IDs the API accepts in one request. */
const MAX_PER_REQUEST = 200;

type Waiter = {
  resolve: (rating: PhotoRating) => void;
  reject: (error: unknown) => void;
};

let waiting = new Map<number, Waiter[]>();

async function requestRatings(batch: [number, Waiter[]][]) {
  try {
    const response = await fetch(`${API_BASE}/v1/photos/ratings`, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ photo_ids: batch.map(([id]) => id) }),
    });
    if (!response.ok) throw new Error("Failed to fetch ratings");
    const { ratings } = (await response.json()) as { ratings: Record<string, PhotoRating> };
    for (const [id, waiters] of batch) {
      for (const { resolve, reject } of waiters) {
        if (ratings[id]) resolve(ratings[id]);
        else reject(new Error(`No rating returned for photo ${id}`));
      }
    }
  } catch (error) {
    for (const [, waiters] of batch) for (const { reject } of waiters) reject(error);
  }
}

function flush() {
  const entries = [...waiting];
  waiting = new Map();
  for (let i = 0; i < entries.length; i += MAX_PER_REQUEST) {
    void requestRatings(entries.slice(i, i + MAX_PER_REQUEST));
  }
}

/**
 * Fetch a photo's rating. A gallery asks for all its photos at about the same
 * moment, so those calls share one request instead of sending one each.
 */
export function fetchPhotoRating(photoId: number): Promise<PhotoRating> {
  return new Promise((resolve, reject) => {
    if (waiting.size === 0) window.setTimeout(flush, COLLECT_MS);
    const waiters = waiting.get(photoId) ?? [];
    waiters.push({ resolve, reject });
    waiting.set(photoId, waiters);
  });
}

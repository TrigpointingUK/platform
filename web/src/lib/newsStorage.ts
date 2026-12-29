/**
 * Site news kept in this browser: the latest news, so that most pages needn't
 * request it, and which items have been dismissed.
 *
 * Dismissals are kept per account, so that members sharing a browser don't
 * hide news from each other. "Pending" ones haven't reached the API yet.
 */
import type { SiteNewsItem } from "./api";

export const NEWS_KEY = "trigpointing_news";
export const DISMISSALS_KEY = "trigpointing_news_dismissals";

/** Holds the dismissals of visitors who aren't signed in */
export const SIGNED_OUT = "signed-out";

interface AccountDismissals {
  dismissed: number[];
  pending: number[];
}

type Dismissals = Record<string, AccountDismissals>;

interface StoredNews {
  items: SiteNewsItem[];
  fetchedAt: number;
}

const NONE: AccountDismissals = { dismissed: [], pending: [] };

export function loadNews(): StoredNews | undefined {
  try {
    const stored = JSON.parse(localStorage.getItem(NEWS_KEY) ?? "null") as StoredNews | null;
    return stored && Array.isArray(stored.items) ? stored : undefined;
  } catch {
    return undefined;
  }
}

export function saveNews(items: SiteNewsItem[]): void {
  try {
    localStorage.setItem(NEWS_KEY, JSON.stringify({ items, fetchedAt: Date.now() }));
  } catch {
    // Storage is full or blocked: the news is requested again next time
  }
}

// Used instead of localStorage where that's full or blocked, until the page closes
let fallback: string | undefined;
const listeners = new Set<() => void>();

/** The stored dismissals, unparsed so that React can compare them */
export function getDismissalsSnapshot(): string {
  if (fallback !== undefined) return fallback;
  try {
    return localStorage.getItem(DISMISSALS_KEY) ?? "";
  } catch {
    return "";
  }
}

/** Watch for changes to dismissals, including those made in other tabs */
export function subscribeToDismissals(listener: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key === DISMISSALS_KEY || event.key === null) listener();
  };
  listeners.add(listener);
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

function parse(snapshot: string): Dismissals {
  try {
    const value = JSON.parse(snapshot) as Dismissals | null;
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

export function dismissalsFor(snapshot: string, account: string): AccountDismissals {
  const stored = parse(snapshot)[account];
  return Array.isArray(stored?.dismissed) && Array.isArray(stored.pending) ? stored : NONE;
}

function save(all: Dismissals): void {
  const snapshot = JSON.stringify(all);
  if (snapshot === getDismissalsSnapshot()) return;
  try {
    localStorage.setItem(DISMISSALS_KEY, snapshot);
    fallback = undefined;
  } catch {
    fallback = snapshot;
  }
  listeners.forEach((listener) => listener());
}

const union = (a: number[], b: number[]) => [...new Set([...a, ...b])];

function update(
  account: string,
  change: (current: AccountDismissals) => AccountDismissals
): void {
  const snapshot = getDismissalsSnapshot();
  save({ ...parse(snapshot), [account]: change(dismissalsFor(snapshot, account)) });
}

/** Hide items at once, and note that the API is still to be told */
export function dismiss(account: string, ids: number[]): void {
  update(account, ({ dismissed, pending }) => ({
    dismissed: union(dismissed, ids),
    // Nobody to tell the API about until they sign in
    pending: account === SIGNED_OUT ? [] : union(pending, ids),
  }));
}

/** Remember what the API already knows: items dismissed here or elsewhere */
export function markSynced(account: string, ids: number[]): void {
  update(account, ({ dismissed, pending }) => ({
    dismissed: union(dismissed, ids),
    pending: pending.filter((id) => !ids.includes(id)),
  }));
}

/** Give a member the dismissals made in this browser before they signed in */
export function claimSignedOutDismissals(account: string): void {
  const snapshot = getDismissalsSnapshot();
  const { dismissed } = dismissalsFor(snapshot, SIGNED_OUT);
  if (dismissed.length === 0) return;
  const rest = parse(snapshot);
  delete rest[SIGNED_OUT];
  const mine = dismissalsFor(snapshot, account);
  const unknown = dismissed.filter((id) => !mine.dismissed.includes(id));
  save({
    ...rest,
    [account]: {
      dismissed: union(mine.dismissed, dismissed),
      pending: union(mine.pending, unknown),
    },
  });
}

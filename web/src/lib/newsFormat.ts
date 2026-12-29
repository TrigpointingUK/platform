/** Today's date in the UK as YYYY-MM-DD, which is how news dates are given */
export function ukToday(now = new Date()): string {
  // Swedish dates are written this way
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/London" }).format(now);
}

/** Add days to a YYYY-MM-DD date */
export function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** A YYYY-MM-DD date for display, e.g. "3 Jan 2027" */
export function formatNewsDate(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/**
 * Whether a link is a path on this site, a web address, or neither. The API
 * makes the same checks; this covers links still being typed.
 */
export function newsLinkKind(link: string): "site" | "web" | null {
  if (/[\s\\]/.test(link)) return null;
  if (/^\/(?!\/)/.test(link)) return "site";
  if (!/^https?:\/\/[^/]/i.test(link)) return null;
  try {
    new URL(link);
    return "web";
  } catch {
    return null;
  }
}

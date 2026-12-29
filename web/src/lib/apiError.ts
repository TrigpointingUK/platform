/**
 * The API's explanation from a failed request made with authenticatedFetch
 * (whose errors read "HTTP <status>: <body>"), if it gave one.
 *
 * Understands both a plain `detail` string and FastAPI's validation errors,
 * where `detail` is a list of `{ msg: "Value error, …" }` objects.
 */
export function apiErrorMessage(err: unknown, fallback: string): string {
  if (!(err instanceof Error)) return fallback;
  try {
    const detail: unknown = JSON.parse(err.message.replace(/^HTTP \d+: /, "")).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item: unknown) =>
          item && typeof item === "object" && "msg" in item && typeof item.msg === "string"
            ? item.msg.replace(/^Value error, /, "")
            : null
        )
        .filter((message): message is string => !!message);
      if (messages.length > 0) return messages.join(" ");
    }
  } catch {
    // Not a JSON error body
  }
  return err.message;
}

/**
 * Whether the API refused the request itself (a 4xx), so that sending the same
 * thing again can't succeed. Relies on the same "HTTP <status>: <body>" format.
 */
export function isClientError(err: unknown): boolean {
  return err instanceof Error && /^HTTP 4\d\d: /.test(err.message);
}

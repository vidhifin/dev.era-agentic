// Shared HTTP helpers for auth/API calls — defensive parsing + user-friendly
// errors. A non-JSON response (proxy 502, plain-text 500, empty body) must never
// surface a raw "JSON.parse" error, and server internals must never reach users.

/** Parse a response body as JSON without ever throwing (non-JSON/empty → {}). */
export async function safeJson(res: Response): Promise<any> {
  try {
    return await res.json();
  } catch {
    return {};
  }
}

/** Build a user-facing message for an HTTP error; never expose internals on 5xx. */
export function friendlyMessage(status: number, data: any, fallback: string): string {
  return (
    data?.detail ||
    data?.message ||
    (status >= 500
      ? "Something went wrong on our end. Please try again in a moment."
      : fallback)
  );
}

/** Normalise ANY caught error into a friendly message (network/parse/unknown). */
export function toUserMessage(err: any, fallback = "Something went wrong. Please try again."): string {
  const m = typeof err?.message === "string" ? err.message : "";
  if (/failed to fetch|networkerror|load failed|fetch/i.test(m))
    return "Couldn't reach the server. Please check your connection and try again.";
  if (!m || /json|parse|unexpected|undefined|null|cannot read|is not/i.test(m)) return fallback;
  return m;
}

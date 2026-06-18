// Shared API client for the Intrynsic frontend.
//
// All calls use RELATIVE paths (e.g. "/api/stock/RELIANCE"); next.config.mjs
// rewrites /api/* and /auth/* to the backend (BACKEND_URL), so there is no CORS
// and no base URL to configure. Auth is carried by the httpOnly `era_session`
// cookie (set by the backend at login) — every request uses credentials:"include"
// so the cookie travels with it. A legacy localStorage Bearer is still attached if
// present (back-compat), but the cookie is authoritative. On a 401 we clear local
// user state and bounce to /login.

const BASE = process.env.NEXT_PUBLIC_API_URL || ""; // empty → relative → proxy

export class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(status: number, message: string, body: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null; // SSR/RSC safe
  return localStorage.getItem("era_token");
}

function authHeaders(extra?: HeadersInit): HeadersInit {
  const h: Record<string, string> = { ...(extra as Record<string, string>) };
  const token = getToken();
  if (token) h["Authorization"] = `Bearer ${token}`;
  return h;
}

// On an expired/absent session, drop local user state and redirect to login
// (preserving where the user was). Skip when already on an auth page to avoid loops.
function handleUnauthorized(): void {
  if (typeof window === "undefined") return;
  const p = window.location.pathname;
  if (p.startsWith("/login") || p.startsWith("/signup") || p.startsWith("/forgot-password")) return;
  // Guests deliberately have no session. A 401 on a user-scoped call (watchlist,
  // saved chats, profile) is expected for them — don't bounce to login; let the
  // caller handle the ApiError (e.g. show a "sign up to save" prompt).
  try { if (localStorage.getItem("era_guest") === "1") return; } catch { /* ignore */ }
  try {
    localStorage.removeItem("era_token");
    localStorage.removeItem("user");
  } catch { /* ignore */ }
  const next = encodeURIComponent(p + window.location.search);
  window.location.href = `/login?next=${next}`;
}

async function parse<T>(res: Response): Promise<T> {
  const text = await res.text();
  let body: unknown = text;
  if (text) {
    try { body = JSON.parse(text); } catch { /* leave as text */ }
  }
  if (!res.ok) {
    if (res.status === 401) handleUnauthorized();
    const b = body as Record<string, unknown> | string;
    const msg =
      typeof b === "object" && b
        ? String(b.error || b.detail || b.message || res.statusText)
        : res.statusText || `HTTP ${res.status}`;
    throw new ApiError(res.status, msg, body);
  }
  return body as T;
}

export const api = {
  async get<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(BASE + path, {
      ...init,
      method: "GET",
      credentials: "include",
      headers: authHeaders(init?.headers),
    });
    return parse<T>(res);
  },

  async post<T>(path: string, body?: unknown, init?: RequestInit): Promise<T> {
    const res = await fetch(BASE + path, {
      ...init,
      method: "POST",
      credentials: "include",
      headers: authHeaders({ "Content-Type": "application/json", ...(init?.headers as Record<string, string>) }),
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    return parse<T>(res);
  },

  async patch<T>(path: string, body?: unknown, init?: RequestInit): Promise<T> {
    const res = await fetch(BASE + path, {
      ...init,
      method: "PATCH",
      credentials: "include",
      headers: authHeaders({ "Content-Type": "application/json", ...(init?.headers as Record<string, string>) }),
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    return parse<T>(res);
  },

  // Multipart upload — never set Content-Type, the browser adds the boundary.
  async postForm<T>(path: string, form: FormData, init?: RequestInit): Promise<T> {
    const res = await fetch(BASE + path, {
      ...init,
      method: "POST",
      credentials: "include",
      headers: authHeaders(init?.headers), // no Content-Type
      body: form,
    });
    return parse<T>(res);
  },

  // For non-JSON downloads (e.g. CSV/Excel export) — returns the raw Response.
  async getRaw(path: string, init?: RequestInit): Promise<Response> {
    const res = await fetch(BASE + path, { ...init, method: "GET", credentials: "include", headers: authHeaders(init?.headers) });
    if (!res.ok) {
      if (res.status === 401) handleUnauthorized();
      throw new ApiError(res.status, res.statusText, null);
    }
    return res;
  },
};

// Wrap a destructive call so a 428 (step-up required) prompts for the password,
// mints a short-lived step-up token, and retries with the X-Step-Up header.
export async function withStepUp<T>(call: (init?: RequestInit) => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (e) {
    if (e instanceof ApiError && e.status === 428) {
      const pw = typeof window !== "undefined"
        ? window.prompt("Re-enter your password to authorize this change:") : null;
      if (!pw) throw e;
      const r = await api.post<{ step_up_token: string }>("/api/auth/stepup", { password: pw });
      return await call({ headers: { "X-Step-Up": r.step_up_token } });
    }
    throw e;
  }
}

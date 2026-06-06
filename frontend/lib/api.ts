// Shared API client for the ERA frontend.
//
// All calls use RELATIVE paths (e.g. "/api/stock/RELIANCE"); next.config.mjs
// rewrites /api/* and /auth/* to the backend (BACKEND_URL), so there is no CORS
// and no base URL to configure. The JWT (localStorage "era_token") is attached
// as a Bearer token when present.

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

async function parse<T>(res: Response): Promise<T> {
  const text = await res.text();
  let body: unknown = text;
  if (text) {
    try { body = JSON.parse(text); } catch { /* leave as text */ }
  }
  if (!res.ok) {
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
      headers: authHeaders(init?.headers),
    });
    return parse<T>(res);
  },

  async post<T>(path: string, body?: unknown, init?: RequestInit): Promise<T> {
    const res = await fetch(BASE + path, {
      ...init,
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json", ...(init?.headers as Record<string, string>) }),
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    return parse<T>(res);
  },

  async patch<T>(path: string, body?: unknown, init?: RequestInit): Promise<T> {
    const res = await fetch(BASE + path, {
      ...init,
      method: "PATCH",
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
      headers: authHeaders(init?.headers), // no Content-Type
      body: form,
    });
    return parse<T>(res);
  },

  // For non-JSON downloads (e.g. CSV/Excel export) — returns the raw Response.
  async getRaw(path: string, init?: RequestInit): Promise<Response> {
    const res = await fetch(BASE + path, { ...init, method: "GET", headers: authHeaders(init?.headers) });
    if (!res.ok) throw new ApiError(res.status, res.statusText, null);
    return res;
  },
};

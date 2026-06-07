import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// App pages that require login. Everything else — marketing/legal/auth pages and
// the public app pages (/learn, /news, /sectors) — is open. Server-side gate:
// runs before the page renders, so there's no content flash. Token validity
// (expiry) is enforced at the API layer (401 → client bounces to /login).
const GATED = [
  "/dashboard",
  "/screener",
  "/valuation",
  "/macro",
  "/recommendations",
  "/reports",
  "/signals",
  "/ai-research",
  "/watchlist",
  "/broker",
  "/admin",
];

export function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  const isGated = GATED.some((p) => pathname === p || pathname.startsWith(p + "/"));
  if (!isGated) return NextResponse.next();

  // Presence of the httpOnly session cookie = logged in (good enough for routing;
  // the API verifies the signature/expiry on every data call).
  if (req.cookies.has("era_session")) return NextResponse.next();

  const url = req.nextUrl.clone();
  const nextPath = pathname + (req.nextUrl.search || "");
  url.pathname = "/login";
  url.search = "";
  url.searchParams.set("next", nextPath);
  return NextResponse.redirect(url);
}

export const config = {
  // Only run on the gated routes (keeps middleware off static assets, /api, public pages).
  matcher: [
    "/dashboard", "/dashboard/:path*",
    "/screener", "/screener/:path*",
    "/valuation", "/valuation/:path*",
    "/macro", "/macro/:path*",
    "/recommendations", "/recommendations/:path*",
    "/reports", "/reports/:path*",
    "/signals", "/signals/:path*",
    "/ai-research", "/ai-research/:path*",
    "/watchlist", "/watchlist/:path*",
    "/broker", "/broker/:path*",
    "/admin", "/admin/:path*",
  ],
};

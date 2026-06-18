import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// Pages that require login (need a user identity to save/personalise). The
// research pages — dashboard, valuation, screener, macro, ai-research, reports,
// signals, recommendations — are OPEN so people can try the product as a guest
// without an account ("sign-up-less access"). User-scoped data calls inside those
// pages fail soft for guests (see lib/api.ts), prompting an optional free signup.
const GATED = [
  "/watchlist",
  "/broker",
  "/admin",
  "/dashboard/profile",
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
    "/watchlist", "/watchlist/:path*",
    "/broker", "/broker/:path*",
    "/admin", "/admin/:path*",
    "/dashboard/profile", "/dashboard/profile/:path*",
  ],
};

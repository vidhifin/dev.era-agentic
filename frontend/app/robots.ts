import type { MetadataRoute } from "next";
import { headers } from "next/headers";

// One Next build serves BOTH prod (intrynsic.ai, :3000) and dev
// (dev.intrynsic.ai, :3001), so we can't decide crawl policy from a build-time
// env. Branch on the request Host instead (reading headers() makes this route
// dynamic, which is what we want — a per-host robots.txt).
export default async function robots(): Promise<MetadataRoute.Robots> {
  const h = await headers();
  const host = (h.get("host") || "").split(":")[0].toLowerCase();
  const proto = (h.get("x-forwarded-proto") || "https").split(",")[0].trim();
  const site = host ? `${proto}://${host}` : (process.env.NEXT_PUBLIC_SITE_URL || "https://intrynsic.ai");

  // Dev / local / any non-prod host → keep it out of search indexes entirely.
  const isNonProd =
    host.startsWith("dev.") || host === "localhost" || host.startsWith("127.");
  if (isNonProd) {
    return { rules: { userAgent: "*", disallow: "/" } };
  }

  return {
    rules: {
      userAgent: "*",
      allow: "/",
      // Auth-gated app + API are not for indexing.
      disallow: [
        "/dashboard", "/admin", "/broker", "/screener", "/valuation",
        "/macro", "/sectors", "/news", "/ai-research", "/signals",
        "/recommendations", "/reports", "/api/", "/auth/",
      ],
    },
    sitemap: `${site}/sitemap.xml`,
  };
}

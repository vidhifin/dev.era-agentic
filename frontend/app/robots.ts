import type { MetadataRoute } from "next";

const SITE = process.env.NEXT_PUBLIC_SITE_URL || "https://era.fintervue.com";

export default function robots(): MetadataRoute.Robots {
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
    sitemap: `${SITE}/sitemap.xml`,
  };
}

import type { MetadataRoute } from "next";

const SITE = process.env.NEXT_PUBLIC_SITE_URL || "https://era.fintervue.com";

// Public, crawlable routes (the auth-gated app is excluded — see robots.ts).
const PUBLIC_ROUTES = [
  "", "pricing", "features", "how-it-works", "about", "blog", "careers",
  "press", "faq", "privacy", "terms", "security", "cookies", "integrations", "api",
];

export default function sitemap(): MetadataRoute.Sitemap {
  const now = new Date();
  return PUBLIC_ROUTES.map((path) => ({
    url: `${SITE}/${path}`.replace(/\/$/, "") || SITE,
    lastModified: now,
    changeFrequency: path === "" ? "weekly" : "monthly",
    priority: path === "" ? 1 : 0.7,
  }));
}

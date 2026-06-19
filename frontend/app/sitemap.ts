import type { MetadataRoute } from "next";
import { COMPETITORS } from "@/lib/comparison-data";
import { LEARN_ARTICLES } from "@/lib/learn-articles";
import { BLOG_POSTS } from "@/lib/blog-data";

const SITE = process.env.NEXT_PUBLIC_SITE_URL || "https://intrynsic.ai";

// Public, crawlable marketing/info routes (the auth-gated app is excluded — see
// robots.ts). Top-level pages only; deeper content (compare, learn, blog) is
// appended below so AI crawlers and search engines can reach every citable page.
const STATIC_ROUTES = [
  "", "pricing", "features", "how-it-works", "about", "careers",
  "press", "faq", "contact", "privacy", "terms", "security", "cookies",
  "integrations", "api", "compare", "blog", "learn",
];

export default function sitemap(): MetadataRoute.Sitemap {
  const now = new Date();

  const staticEntries: MetadataRoute.Sitemap = STATIC_ROUTES.map((path) => ({
    url: `${SITE}/${path}`.replace(/\/$/, "") || SITE,
    lastModified: now,
    changeFrequency: path === "" ? "weekly" : "monthly",
    priority: path === "" ? 1 : path === "compare" || path === "blog" || path === "learn" ? 0.8 : 0.7,
  }));

  // Per-competitor comparison pages (Intrynsic vs X) — high-value GEO/SEO assets
  // that answer "alternative to <competitor>" queries AI engines field constantly.
  const compareEntries: MetadataRoute.Sitemap = COMPETITORS.map((c) => ({
    url: `${SITE}/compare/${c.slug}`,
    lastModified: now,
    changeFrequency: "monthly",
    priority: 0.7,
  }));

  // Long-form educational articles — exactly the kind of citable content LLMs
  // surface for "how to value a stock / read a P&L" style questions.
  const learnEntries: MetadataRoute.Sitemap = LEARN_ARTICLES.map((a) => ({
    url: `${SITE}/learn/${a.slug}`,
    lastModified: now,
    changeFrequency: "monthly",
    priority: 0.6,
  }));

  // Blog posts.
  const blogEntries: MetadataRoute.Sitemap = BLOG_POSTS.map((p) => ({
    url: `${SITE}/blog/${p.slug}`,
    lastModified: now,
    changeFrequency: "monthly",
    priority: 0.6,
  }));

  return [...staticEntries, ...compareEntries, ...learnEntries, ...blogEntries];
}

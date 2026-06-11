import type { Metadata } from "next";
import { notFound } from "next/navigation";
import ArticleClient, { type BlogPost } from "./ArticleClient";
import { BLOG_POSTS } from "@/lib/blog-data";

const BACKEND   = process.env.BACKEND_URL?.replace(/\/$/, "") ?? "";
const SITE_URL  = (process.env.NEXT_PUBLIC_SITE_URL ?? "https://era-dev.fintervue.com").replace(/\/$/, "");
const SITE_NAME = "Intrynsic Finance";

// ── Shared data-fetching (server-only) ────────────────────────────────────────
async function getPost(slug: string): Promise<BlogPost | null> {
  if (BACKEND) {
    try {
      const res = await fetch(`${BACKEND}/api/blogs/${encodeURIComponent(slug)}`, {
        next: { revalidate: 3600 },
        signal: AbortSignal.timeout(5_000),
      });
      if (res.ok) return res.json() as Promise<BlogPost>;
    } catch {
      // EC2 unreachable — fall through
    }
  }
  return (BLOG_POSTS.find((p) => p.slug === slug) as BlogPost) ?? null;
}

// ── SEO metadata ──────────────────────────────────────────────────────────────
export async function generateMetadata({
  params,
}: {
  params: Promise<{ slug: string }>;
}): Promise<Metadata> {
  const { slug } = await params;
  const post = await getPost(slug);

  if (!post) {
    return {
      title:       "Article Not Found | Intrynsic Finance",
      description: "The requested article could not be found.",
    };
  }

  const canonical   = `${SITE_URL}/blog/${post.slug}`;
  const description = post.meta_description || post.excerpt;
  const images      = post.cover_image ? [{ url: post.cover_image, alt: post.title }] : [];

  return {
    title:      `${post.title} | ${SITE_NAME}`,
    description,
    alternates: { canonical },
    openGraph: {
      title:         post.title,
      description,
      url:           canonical,
      type:          "article",
      siteName:      SITE_NAME,
      publishedTime: post.published_at,
      modifiedTime:  post.published_at,
      authors:       [post.author],
      tags:          post.tags ?? [],
      images,
    },
    twitter: {
      card:        images.length ? "summary_large_image" : "summary",
      title:       post.title,
      description,
      images:      post.cover_image ? [post.cover_image] : [],
    },
    keywords: (post.tags ?? []).join(", "),
  };
}

// ── JSON-LD structured data ───────────────────────────────────────────────────
function buildJsonLd(post: BlogPost) {
  const canonical = `${SITE_URL}/blog/${post.slug}`;

  const article = {
    "@type":           "Article",
    headline:          post.title,
    description:       post.meta_description || post.excerpt,
    datePublished:     post.published_at,
    dateModified:      post.published_at,
    url:               canonical,
    ...(post.cover_image ? { image: post.cover_image } : {}),
    keywords:          (post.tags ?? []).join(", "),
    author: {
      "@type":   "Person",
      name:      post.author,
      jobTitle:  post.author_role,
    },
    publisher: {
      "@type": "Organization",
      name:    SITE_NAME,
      url:     SITE_URL,
    },
    mainEntityOfPage: { "@type": "WebPage", "@id": canonical },
  };

  const breadcrumb = {
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Home",        item: SITE_URL },
      { "@type": "ListItem", position: 2, name: "Intelligence", item: `${SITE_URL}/blog` },
      { "@type": "ListItem", position: 3, name: post.category, item: `${SITE_URL}/blog?category=${encodeURIComponent(post.category)}` },
      { "@type": "ListItem", position: 4, name: post.title,    item: canonical },
    ],
  };

  const graph: object[] = [article, breadcrumb];

  if (post.faq && post.faq.length > 0) {
    graph.push({
      "@type": "FAQPage",
      mainEntity: post.faq.map((item) => ({
        "@type":        "Question",
        name:           item.question,
        acceptedAnswer: { "@type": "Answer", text: item.answer },
      })),
    });
  }

  return { "@context": "https://schema.org", "@graph": graph };
}

// ── Page ──────────────────────────────────────────────────────────────────────
export default async function ArticlePage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = await params;
  const post = await getPost(slug);

  if (!post) notFound();

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(buildJsonLd(post)) }}
      />
      <ArticleClient post={post} />
    </>
  );
}
